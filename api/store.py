"""Saving answered questions and feedback to Postgres."""

from __future__ import annotations

import json
import uuid

from api.rag import Answer, cost_usd
from common.db import get_pool


def log_query(question: str, history_messages: int, answer: Answer, retrieval: str,
              reranker: str) -> str:
    query_id = str(uuid.uuid4())
    u, lat = answer.usage, answer.latency_ms
    cited = [{"number": c.number, "url": c.url, "page_path": c.page_path} for c in answer.citations]
    with get_pool().connection() as conn:
        conn.execute(
            """
            insert into queries (id, question, history_messages, answer, found, cited, retrieved,
                                 retrieval, model, embedding_tokens, input_tokens, output_tokens,
                                 cost_usd, retrieval_ms, first_token_ms, total_ms)
            values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (query_id, question, history_messages, answer.answer, answer.found,
             json.dumps(cited), json.dumps(answer.retrieved), retrieval, u.get("model", ""),
             u.get("embedding_tokens", 0), u.get("input_tokens", 0), u.get("output_tokens", 0),
             cost_usd(u, reranker), lat.get("retrieval", 0), lat.get("first_token"),
             lat.get("total", 0)),
        )
    return query_id


def save_feedback(query_id: str, rating: int, comment: str | None) -> bool:
    """Return False if the query doesn't exist."""
    with get_pool().connection() as conn:
        exists = conn.execute("select 1 from queries where id = %s", (query_id,)).fetchone()
        if not exists:
            return False
        conn.execute("insert into feedback (query_id, rating, comment) values (%s, %s, %s)",
                     (query_id, rating, comment))
    return True


def list_feedback(limit: int = 50, rating: int | None = None) -> list[dict]:
    with get_pool().connection() as conn:
        rows = conn.execute(
            """
            select f.created_at, f.rating, f.comment, q.id, q.question, q.answer, q.found, q.cited
            from feedback f join queries q on q.id = f.query_id
            where %(rating)s::smallint is null or f.rating = %(rating)s
            order by f.created_at desc
            limit %(limit)s
            """,
            {"rating": rating, "limit": limit},
        ).fetchall()
    keys = ["created_at", "rating", "comment", "query_id", "question", "answer", "found", "cited"]
    return [dict(zip(keys, r)) | {"created_at": r[0].isoformat(), "query_id": str(r[3])}
            for r in rows]
