"""
Retrieval: vector search, or hybrid (keyword + vector fused with RRF), optionally reranked.

  vector  - nearest chunks by cosine distance (pgvector)
  hybrid  - top N by vector + top N by Postgres full-text search, combined with
            Reciprocal Rank Fusion: score = 1/(60 + vector_rank) + 1/(60 + keyword_rank).
            RRF only uses ranks, so the two very different score scales never need tuning.
  rerank  - a cross-encoder (Cohere or bge) reads the question and each candidate together
            and re-sorts the top candidates. Slower, but much better at judging relevance.

Note on "BM25": Postgres full-text ranking (ts_rank_cd) is BM25-like (term frequency,
length normalization) but has no IDF, so words that appear everywhere count as much as rare
ones. We drop "fastapi" from keyword queries for that reason.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from api.rerank import rerank
from common.config import (HYBRID_CANDIDATES, RERANK_CANDIDATES, RERANKER, RETRIEVAL_MODE,
                           RRF_K)
from common.db import get_pool
from common.embeddings import embed_query

# Words too common in these docs to help keyword search (no IDF in ts_rank).
DOMAIN_STOPWORDS = re.compile(r"\bfast\s?api\b", re.IGNORECASE)


@dataclass
class Retrieved:
    id: str
    page_path: str
    heading_path: str
    url: str
    content: str
    similarity: float   # cosine similarity to the question, 1 = identical
    score: float = 0.0  # ranking score of the current method (cosine, RRF, or reranker)


COLUMNS = "c.id, c.page_path, c.heading_path, c.url, c.content"

VECTOR_SQL = f"""
select {COLUMNS}, 1 - (c.embedding <=> %(q)s) as similarity, 1 - (c.embedding <=> %(q)s) as score
from chunks c
order by c.embedding <=> %(q)s
limit %(limit)s
"""

HYBRID_SQL = f"""
with vec as (
    select id, row_number() over (order by dist) as rnk
    from (select id, embedding <=> %(q)s as dist from chunks
          order by embedding <=> %(q)s limit %(n)s) v
),
query as (
    -- plainto_tsquery ANDs every word, which rarely matches a whole question;
    -- switch to OR so any matching term counts, and let ranking sort it out.
    select replace(plainto_tsquery('english', %(text)s)::text, '&', '|')::tsquery as tsq
),
kw as (
    select id, row_number() over (order by rank desc) as rnk
    from (select c.id, ts_rank_cd(c.fts, query.tsq, 32) as rank
          from chunks c, query
          where c.fts @@ query.tsq
          order by rank desc limit %(n)s) k
),
fused as (
    select coalesce(vec.id, kw.id) as id,
           (coalesce(1.0 / (%(rrf_k)s + vec.rnk), 0)
            + coalesce(1.0 / (%(rrf_k)s + kw.rnk), 0))::float8 as score
    from vec full outer join kw on vec.id = kw.id
)
select {COLUMNS}, 1 - (c.embedding <=> %(q)s) as similarity, f.score
from fused f join chunks c on c.id = f.id
order by f.score desc
limit %(limit)s
"""


def retrieve(question: str, k: int, mode: str | None = None,
             reranker: str | None = None) -> tuple[list[Retrieved], int]:
    """Return the top k chunks and the embedding tokens used.
    mode / reranker default to RETRIEVAL_MODE / RERANKER from .env."""
    mode = mode or RETRIEVAL_MODE
    reranker = reranker or RERANKER
    limit = max(k, RERANK_CANDIDATES) if reranker != "none" else k

    qvec, tokens = embed_query(question)
    with get_pool().connection() as conn:
        if mode == "vector":
            rows = conn.execute(VECTOR_SQL, {"q": qvec, "limit": limit}).fetchall()
        elif mode == "hybrid":
            keyword_text = DOMAIN_STOPWORDS.sub(" ", question)
            rows = conn.execute(HYBRID_SQL, {
                "q": qvec, "text": keyword_text, "n": max(HYBRID_CANDIDATES, limit),
                "rrf_k": RRF_K, "limit": limit,
            }).fetchall()
        else:
            raise ValueError(f"unknown retrieval mode: {mode}")

    chunks = [Retrieved(*r) for r in rows]
    if reranker != "none":
        chunks = rerank(question, chunks, k, reranker)
    return chunks[:k], tokens
