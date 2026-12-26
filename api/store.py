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


def _num(v, digits=None):
    if v is None:
        return None
    v = float(v)
    return round(v, digits) if digits is not None else v


def usage_stats(days: int = 7) -> dict:
    """Cost per query, latency percentiles, volume and feedback for the last `days` days."""
    params = {"days": days}
    with get_pool().connection() as conn:
        s = conn.execute(
            """
            select count(*),
                   coalesce(sum(cost_usd), 0), avg(cost_usd),
                   percentile_cont(0.5)  within group (order by total_ms),
                   percentile_cont(0.95) within group (order by total_ms),
                   percentile_cont(0.5)  within group (order by first_token_ms),
                   percentile_cont(0.95) within group (order by first_token_ms),
                   avg(retrieval_ms),
                   coalesce(sum(input_tokens), 0), coalesce(sum(output_tokens), 0),
                   avg(case when found then 0 else 1 end)
            from queries
            where created_at > now() - make_interval(days => %(days)s)
            """, params).fetchone()
        daily = conn.execute(
            """
            select (created_at at time zone 'utc')::date as day, count(*),
                   coalesce(sum(cost_usd), 0),
                   percentile_cont(0.5)  within group (order by total_ms),
                   percentile_cont(0.95) within group (order by total_ms)
            from queries
            where created_at > now() - make_interval(days => %(days)s)
            group by 1 order by 1
            """, params).fetchall()
        fb = conn.execute(
            """
            select count(*) filter (where rating = 1), count(*) filter (where rating = -1)
            from feedback
            where created_at > now() - make_interval(days => %(days)s)
            """, params).fetchone()
    from common.config import LLM_PRICE_IN_PER_M, LLM_PRICE_OUT_PER_M
    return {
        "days": days,
        "queries": s[0],
        "cost_total_usd": _num(s[1], 6),
        "cost_per_query_usd": _num(s[2], 6),
        "latency_ms": {"p50": _num(s[3], 0), "p95": _num(s[4], 0),
                       "first_token_p50": _num(s[5], 0), "first_token_p95": _num(s[6], 0),
                       "retrieval_avg": _num(s[7], 0)},
        "tokens": {"input": s[8], "output": s[9]},
        "not_found_rate": _num(s[10], 4),
        "feedback": {"up": fb[0], "down": fb[1]},
        "prices_configured": bool(LLM_PRICE_IN_PER_M or LLM_PRICE_OUT_PER_M),
        "daily": [{"day": d.isoformat(), "queries": n, "cost_usd": _num(c, 6),
                   "p50_ms": _num(p50, 0), "p95_ms": _num(p95, 0)}
                  for d, n, c, p50, p95 in daily],
    }


def recent_queries(limit: int = 50) -> list[dict]:
    with get_pool().connection() as conn:
        rows = conn.execute(
            """
            select q.id, q.created_at, q.question, q.found, q.retrieval, q.model,
                   q.input_tokens, q.output_tokens, q.cost_usd, q.retrieval_ms,
                   q.first_token_ms, q.total_ms,
                   (select rating from feedback f where f.query_id = q.id
                    order by f.created_at desc limit 1)
            from queries q
            order by q.created_at desc
            limit %s
            """, (limit,)).fetchall()
    keys = ["query_id", "created_at", "question", "found", "retrieval", "model", "input_tokens",
            "output_tokens", "cost_usd", "retrieval_ms", "first_token_ms", "total_ms", "rating"]
    return [dict(zip(keys, r)) | {"query_id": str(r[0]), "created_at": r[1].isoformat()}
            for r in rows]
