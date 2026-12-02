"""
The RAG pipeline: retrieve -> gate -> build prompt -> call LLM -> extract citations.

Used by the /ask and /ask/stream endpoints and by eval/run_eval.py, so the eval tests the
same prompt, gates and citation logic that users get.
"""

from __future__ import annotations

import re
import time
from collections.abc import Iterator
from dataclasses import asdict, dataclass, field

from api.llm import LLMResponse, get_llm
from api.retrieval import Retrieved, retrieve
from common.config import (EMBED_PRICE_PER_M, LLM_PRICE_IN_PER_M, LLM_PRICE_OUT_PER_M,
                           MIN_RERANK_SCORE, MIN_SIMILARITY, RERANK_PRICE_PER_SEARCH, RERANKER,
                           TOP_K)

NOT_FOUND = "I couldn't find this in the docs."

SYSTEM_PROMPT = f"""You are a support assistant for the FastAPI web framework.

Answer the user's question using ONLY the numbered documentation excerpts provided.
Rules:
- Cite every claim with the excerpt number in square brackets, like [1] or [2][3].
- Do not use outside knowledge, even if you know the answer.
- If the excerpts answer the question only partly, answer the part they support,
  cite it, and say briefly what the docs don't cover.
- Only if the excerpts contain nothing relevant to the question, reply exactly:
  "{NOT_FOUND}" and nothing else.
- Include short code examples only when they appear in, or follow directly from, the excerpts.
- Be concise and direct."""


@dataclass
class Citation:
    number: int
    heading_path: str
    url: str
    page_path: str


@dataclass
class Answer:
    answer: str
    citations: list[Citation]
    found: bool
    retrieved: list[dict] = field(default_factory=list)   # for debugging, eval and logging
    usage: dict = field(default_factory=dict)
    latency_ms: dict = field(default_factory=dict)


# ---------- shared steps ----------

def format_context(chunks: list[Retrieved]) -> str:
    return "\n\n".join(
        f"[{i}] {c.heading_path}\nSource: {c.url}\n\n{c.content}" for i, c in enumerate(chunks, 1)
    )


def retrieval_query(question: str, history: list[dict] | None) -> str:
    """Follow-ups like "and for routers?" retrieve badly on their own, so prepend the
    previous user question. (An LLM query rewrite would be better but adds a call.)"""
    previous = [m["content"] for m in (history or []) if m["role"] == "user"]
    return f"{previous[-1]}\n{question}" if previous else question


def describe(chunks: list[Retrieved]) -> list[dict]:
    return [{"number": i, "id": c.id, "page_path": c.page_path, "heading_path": c.heading_path,
             "url": c.url, "similarity": round(c.similarity, 4), "score": round(c.score, 4)}
            for i, c in enumerate(chunks, 1)]


def below_threshold(chunks: list[Retrieved], reranker: str) -> bool:
    if not chunks:
        return True
    if max(c.similarity for c in chunks) < MIN_SIMILARITY:
        return True
    return reranker != "none" and MIN_RERANK_SCORE > 0 and chunks[0].score < MIN_RERANK_SCORE


def build_messages(question: str, chunks: list[Retrieved], history: list[dict] | None) -> list[dict]:
    # Earlier turns are plain text; excerpts are attached only to the latest question.
    return [*(history or []), {
        "role": "user",
        "content": f"Documentation excerpts:\n\n{format_context(chunks)}\n\nQuestion: {question}",
    }]


def extract_citations(text: str, chunks: list[Retrieved]) -> list[Citation]:
    cited = sorted({int(n) for n in re.findall(r"\[(\d+)\]", text)})
    return [Citation(n, chunks[n - 1].heading_path, chunks[n - 1].url, chunks[n - 1].page_path)
            for n in cited if 1 <= n <= len(chunks)]


def is_found(text: str) -> bool:
    return NOT_FOUND.lower().rstrip(".") not in text.lower()


def cost_usd(usage: dict, reranker: str) -> float:
    return (usage.get("input_tokens", 0) * LLM_PRICE_IN_PER_M
            + usage.get("output_tokens", 0) * LLM_PRICE_OUT_PER_M
            + usage.get("embedding_tokens", 0) * EMBED_PRICE_PER_M) / 1_000_000 \
        + (RERANK_PRICE_PER_SEARCH if reranker == "cohere" else 0.0)


# ---------- non-streaming (eval and /ask) ----------

def generate(question: str, chunks: list[Retrieved], history: list[dict] | None = None,
             embed_tokens: int = 0, retrieval_ms: float = 0, reranker: str | None = None) -> Answer:
    """Answer a question from already-retrieved chunks."""
    reranker = reranker or RERANKER
    usage = {"embedding_tokens": embed_tokens, "model": "", "input_tokens": 0, "output_tokens": 0}

    if below_threshold(chunks, reranker):
        return Answer(NOT_FOUND, [], False, describe(chunks), usage,
                      {"retrieval": round(retrieval_ms), "llm": 0, "total": round(retrieval_ms)})

    t0 = time.perf_counter()
    resp = get_llm().complete(SYSTEM_PROMPT, build_messages(question, chunks, history))
    llm_ms = (time.perf_counter() - t0) * 1000
    usage.update(model=resp.model, input_tokens=resp.input_tokens, output_tokens=resp.output_tokens)

    return Answer(resp.text, extract_citations(resp.text, chunks), is_found(resp.text),
                  describe(chunks), usage,
                  {"retrieval": round(retrieval_ms), "llm": round(llm_ms),
                   "total": round(retrieval_ms + llm_ms)})


def answer_question(question: str, history: list[dict] | None = None, k: int = TOP_K) -> Answer:
    t0 = time.perf_counter()
    chunks, embed_tokens = retrieve(retrieval_query(question, history), k)
    return generate(question, chunks, history, embed_tokens, (time.perf_counter() - t0) * 1000)


def to_dict(a: Answer) -> dict:
    return asdict(a)


# ---------- streaming (/ask/stream) ----------

def stream_answer(question: str, history: list[dict] | None = None,
                  k: int = TOP_K) -> Iterator[tuple[str, dict]]:
    """Yield (event, data) pairs:
         sources - the numbered chunks the answer can cite (sent before any text)
         token   - a piece of answer text
         done    - final answer, citations, usage, latency (and an Answer for logging)
    """
    t0 = time.perf_counter()
    chunks, embed_tokens = retrieve(retrieval_query(question, history), k)
    retrieval_ms = (time.perf_counter() - t0) * 1000
    sources = describe(chunks)
    yield "sources", {"sources": sources}

    usage = {"embedding_tokens": embed_tokens, "model": "", "input_tokens": 0, "output_tokens": 0}
    first_token_ms = None

    if below_threshold(chunks, RERANKER):
        text = NOT_FOUND
        yield "token", {"text": text}
    else:
        final: LLMResponse | None = None
        for item in get_llm().stream(SYSTEM_PROMPT, build_messages(question, chunks, history)):
            if isinstance(item, str):
                if first_token_ms is None:
                    first_token_ms = (time.perf_counter() - t0) * 1000
                yield "token", {"text": item}
            else:
                final = item
        text = final.text if final else ""
        if final:
            usage.update(model=final.model, input_tokens=final.input_tokens,
                         output_tokens=final.output_tokens)

    total_ms = (time.perf_counter() - t0) * 1000
    citations = extract_citations(text, chunks)
    answer = Answer(text, citations, is_found(text), sources, usage,
                    {"retrieval": round(retrieval_ms),
                     "first_token": round(first_token_ms) if first_token_ms else None,
                     "total": round(total_ms)})
    yield "done", {"answer": answer}
