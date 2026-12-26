"""
FastAPI service.

    uvicorn api.main:app --reload

Every route is served both at the root (/ask/stream) and under /api (/api/ask/stream).
The /api form is what the deployed site uses: CloudFront (or nginx in docker-compose)
sends /api/* to this service and everything else to the static frontend, so the browser
talks to a single origin.

Endpoints
  POST /ask/stream      streamed answer (Server-Sent Events): sources -> token... -> done
  POST /ask             the same answer as one JSON response
  POST /feedback        thumbs up/down (+ optional comment) for an answer
  GET  /meta            docs version and retrieval settings, shown in the UI
  GET  /health
  Admin (header X-Admin-Token: $ADMIN_TOKEN):
  GET  /admin/stats     cost per query, p50/p95 latency, volume, feedback counts
  GET  /admin/queries   recent questions with latency and cost
  GET  /admin/feedback  recent feedback with the question and answer
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections import defaultdict, deque
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from api.rag import answer_question, stream_answer, to_dict
from api.store import list_feedback, log_query, recent_queries, save_feedback, usage_stats
from common.config import (ADMIN_TOKEN, ALLOWED_ORIGINS, HISTORY_MESSAGES, RATE_LIMIT_PER_10MIN,
                           RERANKER, RETRIEVAL_MODE)
from common.db import apply_schema, close_pool, get_pool

log = logging.getLogger("askdocs")
RETRIEVAL = RETRIEVAL_MODE + ("" if RERANKER == "none" else f"+{RERANKER}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    try:
        apply_schema()   # creates tables if missing; safe to run on every start
    except Exception as e:  # don't crash the app if the database is briefly unreachable
        log.warning("could not apply schema at startup: %s", e)
    yield
    close_pool()


app = FastAPI(title="Ask the FastAPI Docs", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=ALLOWED_ORIGINS,
                   allow_methods=["GET", "POST"], allow_headers=["*"])
router = APIRouter()


# ---------- rate limiting (in memory, per client IP) ----------
# A public demo calls paid APIs, so cap how often one visitor can ask.

_hits: dict[str, deque] = defaultdict(deque)
_hits_lock = threading.Lock()


def client_ip(request: Request) -> str:
    # Behind CloudFront: CloudFront-Viewer-Address is set by CloudFront itself ("ip:port"),
    # so a visitor can't fake it the way they can prepend values to X-Forwarded-For.
    viewer = request.headers.get("cloudfront-viewer-address", "")
    if viewer:
        return viewer.rsplit(":", 1)[0]
    forwarded = request.headers.get("x-forwarded-for", "")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def rate_limit(request: Request) -> None:
    if RATE_LIMIT_PER_10MIN <= 0:
        return
    ip = client_ip(request)
    now, window = time.monotonic(), 600
    with _hits_lock:
        q = _hits[ip]
        while q and now - q[0] > window:
            q.popleft()
        if len(q) >= RATE_LIMIT_PER_10MIN:
            raise HTTPException(429, f"Limit of {RATE_LIMIT_PER_10MIN} questions per 10 minutes "
                                     "reached. Try again in a few minutes.")
        q.append(now)


def require_admin(x_admin_token: str = Header(default="")) -> None:
    if not ADMIN_TOKEN or x_admin_token != ADMIN_TOKEN:
        raise HTTPException(404)   # 404, not 401: don't advertise that the endpoint exists


# ---------- models ----------

class Message(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=8000)


class AskRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    history: list[Message] = []   # earlier turns, for follow-up questions

    def trimmed_history(self) -> list[dict]:
        return [m.model_dump() for m in self.history[-HISTORY_MESSAGES:]] if HISTORY_MESSAGES else []


class FeedbackRequest(BaseModel):
    query_id: str
    rating: Literal[-1, 1]
    comment: str | None = Field(default=None, max_length=1000)


# ---------- endpoints ----------

@router.get("/health")
def health():
    return {"status": "ok"}


@router.get("/meta")
def meta():
    with get_pool().connection() as conn:
        row = conn.execute("select version, count(*), count(distinct page_path) from chunks "
                           "group by version order by count(*) desc limit 1").fetchone()
    return {"docs_version": row[0] if row else None, "chunks": row[1] if row else 0,
            "pages": row[2] if row else 0, "retrieval": RETRIEVAL}


@router.post("/ask", dependencies=[Depends(rate_limit)])
def ask(req: AskRequest):
    # Plain `def`: the DB and LLM clients are synchronous, so FastAPI runs this in a thread pool.
    history = req.trimmed_history()
    result = answer_question(req.question, history)
    query_id = None
    try:
        query_id = log_query(req.question, len(history), result, RETRIEVAL, RERANKER)
    except Exception as e:
        log.warning("could not log query: %s", e)
    return {**to_dict(result), "query_id": query_id}


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


@router.post("/ask/stream", dependencies=[Depends(rate_limit)])
def ask_stream(req: AskRequest):
    history = req.trimmed_history()

    def events():
        try:
            for event, data in stream_answer(req.question, history):
                if event != "done":
                    yield _sse(event, data)
                    continue
                answer = data["answer"]
                query_id = None
                try:
                    query_id = log_query(req.question, len(history), answer, RETRIEVAL, RERANKER)
                except Exception as e:
                    log.warning("could not log query: %s", e)
                yield _sse("done", {
                    "query_id": query_id,
                    "found": answer.found,
                    "cited": [c.number for c in answer.citations],
                    "latency_ms": answer.latency_ms,
                })
        except Exception as e:
            log.exception("stream failed")
            yield _sse("error", {"message": "Something went wrong while answering. "
                                            "Try again in a moment.", "detail": type(e).__name__})

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@router.post("/feedback")
def feedback(req: FeedbackRequest):
    if not save_feedback(req.query_id, req.rating, req.comment):
        raise HTTPException(404, "Unknown query_id")
    return {"status": "saved"}


@router.get("/admin/stats", dependencies=[Depends(require_admin)])
def admin_stats(days: int = Query(7, ge=1, le=90)):
    return usage_stats(days)


@router.get("/admin/queries", dependencies=[Depends(require_admin)])
def admin_queries(limit: int = Query(50, ge=1, le=500)):
    return recent_queries(limit)


@router.get("/admin/feedback", dependencies=[Depends(require_admin)])
def admin_feedback(limit: int = Query(50, ge=1, le=500), rating: Literal[-1, 1] | None = None):
    return list_feedback(limit, rating)


app.include_router(router)
app.include_router(router, prefix="/api")
