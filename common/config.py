"""Settings shared by ingestion, the API and the eval scripts. All come from .env."""

import os

from dotenv import load_dotenv

load_dotenv()

DATABASE_URL = os.environ.get("DATABASE_URL", "")

EMBEDDING_MODEL = os.environ.get("EMBEDDING_MODEL", "text-embedding-3-small")
EMBEDDING_DIM = 1536  # must match vector(1536) in db/schema.sql

# Which LLM answers questions: "anthropic" or "openai"
LLM_PROVIDER = os.environ.get("LLM_PROVIDER", "anthropic")
LLM_MODEL = os.environ.get("LLM_MODEL", "")  # empty = provider default (see api/llm.py)

# The eval judge. Use a stronger model than the one answering, so it can catch its mistakes.
JUDGE_PROVIDER = os.environ.get("JUDGE_PROVIDER", "anthropic")
JUDGE_MODEL = os.environ.get("JUDGE_MODEL", "claude-sonnet-5-5")

# Prices in USD per 1M tokens, for cost-per-query numbers. Copy them from your provider's
# pricing page for the model in LLM_MODEL. Left at 0, eval reports tokens but not cost.
LLM_PRICE_IN_PER_M = float(os.environ.get("LLM_PRICE_IN_PER_M", "0"))
LLM_PRICE_OUT_PER_M = float(os.environ.get("LLM_PRICE_OUT_PER_M", "0"))
EMBED_PRICE_PER_M = float(os.environ.get("EMBED_PRICE_PER_M", "0.02"))

# Retrieval experiments (each can also be overridden per eval run with CLI flags)
RETRIEVAL_MODE = os.environ.get("RETRIEVAL_MODE", "vector")      # vector | hybrid
HYBRID_CANDIDATES = int(os.environ.get("HYBRID_CANDIDATES", "40"))  # taken from each search
RRF_K = int(os.environ.get("RRF_K", "60"))                          # standard RRF constant
RERANKER = os.environ.get("RERANKER", "none")                    # none | cohere | bge
RERANK_MODEL = os.environ.get("RERANK_MODEL", "")                # empty = default per reranker
RERANK_CANDIDATES = int(os.environ.get("RERANK_CANDIDATES", "30"))  # chunks sent to the reranker
RERANK_PRICE_PER_SEARCH = float(os.environ.get("RERANK_PRICE_PER_SEARCH", "0"))  # USD, Cohere

TOP_K = int(os.environ.get("TOP_K", "6"))
# "I don't know" gates, checked before calling the LLM:
#  MIN_SIMILARITY   - best cosine similarity among retrieved chunks. Eval data showed cosine
#                     can't separate answerable from unanswerable questions, so this is only a
#                     floor for clearly off-topic questions (lowest answerable in eval: 0.37).
#  MIN_RERANK_SCORE - top reranker relevance score (0-1, Cohere). 0 = off. Pick a value with
#                     `python -m eval.calibrate_threshold <results file>`.
MIN_SIMILARITY = float(os.environ.get("MIN_SIMILARITY", "0.30"))
MIN_RERANK_SCORE = float(os.environ.get("MIN_RERANK_SCORE", "0"))

# Web API
ALLOWED_ORIGINS = [o.strip() for o in
                   os.environ.get("ALLOWED_ORIGINS", "http://localhost:3000").split(",") if o.strip()]
ADMIN_TOKEN = os.environ.get("ADMIN_TOKEN", "")          # empty = admin endpoints disabled
RATE_LIMIT_PER_10MIN = int(os.environ.get("RATE_LIMIT_PER_10MIN", "20"))  # per client IP, 0 = off
HISTORY_MESSAGES = int(os.environ.get("HISTORY_MESSAGES", "6"))  # earlier turns sent to the LLM
