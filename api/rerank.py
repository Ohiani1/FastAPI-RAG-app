"""
Rerankers: re-sort retrieved candidates with a cross-encoder.

  cohere - Cohere Rerank API (hosted). Needs COHERE_API_KEY and `pip install cohere`.
  bge    - BAAI bge-reranker running locally. Needs `pip install sentence-transformers`;
           downloads the model (~1 GB) on first use. Free, but slower on a laptop CPU.
"""

from __future__ import annotations

import os
import threading
import time
from typing import TYPE_CHECKING

from common.config import RERANK_MODEL

if TYPE_CHECKING:
    from api.retrieval import Retrieved

DEFAULT_MODELS = {"cohere": "rerank-v5.0-fast", "bge": "BAAI/bge-reranker-base"}
_clients: dict = {}

# Cohere trial keys allow 10 rerank calls per minute. Space calls out so we never hit the
# limit, even with several eval workers. Set COHERE_MAX_PER_MIN=0 with a production key.
MAX_PER_MIN = float(os.environ.get("COHERE_MAX_PER_MIN", "9"))
_throttle_lock = threading.Lock()
_next_call_at = 0.0


def _wait_for_slot() -> None:
    global _next_call_at
    if MAX_PER_MIN <= 0:
        return
    with _throttle_lock:
        now = time.monotonic()
        wait = _next_call_at - now
        _next_call_at = max(now, _next_call_at) + 60.0 / MAX_PER_MIN
    if wait > 0:
        time.sleep(wait)


def _cohere_scores(question: str, docs: list[str], model: str) -> list[float]:
    if "cohere" not in _clients:
        import cohere
        _clients["cohere"] = cohere.ClientV2(
            api_key=os.environ.get("COHERE_API_KEY") or os.environ.get("CO_API_KEY"))
    # Throttled to stay under the per-minute limit; if a 429 still happens, back off and retry.
    for attempt in range(8):
        _wait_for_slot()
        try:
            resp = _clients["cohere"].rerank(model=model, query=question, documents=docs,
                                             top_n=len(docs))
            break
        except Exception as e:
            limited = "429" in str(e) or "TooManyRequests" in type(e).__name__ \
                or "throttl" in str(e).lower()
            if not limited or attempt == 7:
                raise
            time.sleep(10 * (attempt + 1))
    scores = [0.0] * len(docs)
    for r in resp.results:
        scores[r.index] = r.relevance_score
    return scores


def _bge_scores(question: str, docs: list[str], model: str) -> list[float]:
    if "bge" not in _clients:
        from sentence_transformers import CrossEncoder
        _clients["bge"] = CrossEncoder(model, max_length=512)
    return [float(s) for s in _clients["bge"].predict([(question, d) for d in docs])]


def rerank(question: str, chunks: list[Retrieved], k: int, reranker: str) -> list[Retrieved]:
    if not chunks:
        return chunks
    model = RERANK_MODEL or DEFAULT_MODELS[reranker]
    docs = [c.content for c in chunks]
    scorer = {"cohere": _cohere_scores, "bge": _bge_scores}[reranker]
    scores = scorer(question, docs, model)
    for c, s in zip(chunks, scores):
        c.score = s
    return sorted(chunks, key=lambda c: c.score, reverse=True)[:k]
