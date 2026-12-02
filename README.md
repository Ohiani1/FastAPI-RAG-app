# Ask the FastAPI Docs

A support assistant that answers FastAPI questions using only the official documentation,
cites the exact doc section for every claim, and says "I couldn't find this in the docs"
instead of guessing. Built for developers who'd otherwise dig through docs pages and GitHub Discussions.

> **Status:** ingestion, retrieval (vector, hybrid, reranking), answering API and evaluation
> harness are working. Frontend and deployment are in progress.

**Live demo:** coming soon

## How it works

```
FastAPI repo (docs/en + docs_src)
  -> ingest: resolve code includes, clean MkDocs markup, chunk at H2/H3 headings
  -> embed (text-embedding-3-small) -> Postgres + pgvector (Supabase)
  -> /ask: embed question
           -> retrieve 30 candidates (vector search, or hybrid: vector + full-text fused with RRF)
           -> rerank with Cohere rerank-v5.0-fast -> top 6 chunks
           -> LLM with numbered excerpts -> answer + citations
```
- 144 docs pages -> 1,056 heading-based chunks (~248k tokens; full embedding cost about $0.005)
- Each chunk stores page, heading path, URL with anchor, and the docs commit SHA
- Re-ingestion is incremental: only chunks whose content hash changed get re-embedded
- Retrieval mode and reranker are config switches (`RETRIEVAL_MODE`, `RERANKER`), so every
  experiment below is one eval run with different flags
- The LLM provider is swappable (Anthropic or OpenAI) through one wrapper

## Evaluation

49 questions:
- **31** real questions from GitHub Discussions where the accepted answer cited a docs page
- **9** about docs pages added in 2026, which most models haven't seen in training, to check
  that answers come from the docs and not from model memory
- **9** the docs don't answer, including two invented features ("FastAPI's built-in rate
  limiter", `@app.cache`) and hard negatives where the docs mention the topic but don't answer it

Measured: retrieval hit@k and MRR against the expected pages; answer quality scored by an
LLM judge (Claude Sonnet) on relevance, groundedness and citations, plus whether unanswerable
questions are correctly declined. Hand spot-checks: agreed with the judge on [X/10] verdicts.

### Results

All runs use the same 40 answerable + 9 unanswerable questions, top 6 chunks sent to the
LLM (claude-haiku-5-5).

| Run | Retrieval | Questions | hit@5 | hit@10 | MRR | Answer pass | Groundedness | Correct declines | Cost/query | p50 | p95 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| baseline: vector-only, heading chunks | vector | 40+9 | 75% | 80% | 0.65 | 68% | 4.55 | 100% | $0.0005 | 3,101 ms | 5,740 ms |
| hybrid (RRF) | hybrid | 40+9 | 75% | 80% | 0.61 | 57% | 4.58 | 100% | $0.0006 | 3,225 ms | 6,198 ms |
| hybrid + Cohere rerank | hybrid+cohere:default | 40+9 | 80% | 80% | 0.74 | 72% | 4.62 | 100% | $0.0006 | 24,511 ms | 27,459 ms |
| vector + Cohere rerank | vector+cohere:default | 40+9 | 80% | 80% | 0.74 | 75% | 4.55 | 100% | $0.0006 | 24,864 ms | 27,278 ms |

\* 8 of this run's 40 judge replies were cut off and counted as failures (see "What broke" #4); being re-judged.
† Cohere runs used a rate-limited trial key, so the measured latency (~25 s) is mostly
throttling and doesn't reflect real latency. Cost excludes Cohere fees (free on the trial key).

### What the experiments showed

- **Hybrid search alone didn't help.** hit@5 stayed at 75% and MRR dropped from 0.65 to 0.61.
  Postgres full-text ranking (`ts_rank_cd`) has no IDF, so in natural-language questions the
  common words ("request", "parameter", "response") weigh as much as the distinctive ones,
  and fusing that weaker ranking pushed some good vector results down.
- **The reranker was the real gain.** hit@1 went from 58% to 70% and MRR from 0.65 to 0.74.
  Example: for "What status code does FastAPI return when the body is too large?", the right
  page was at rank 5 in the hybrid run, but the chunk with the answer wasn't in the 6 sent to
  the LLM, so it answered "the docs don't say." After reranking, that chunk was first and the
  answer was "413 Content Too Large" with a correct citation.
- **Hybrid + rerank = vector + rerank** on retrieval, so the default is **vector + Cohere
  rerank**: same quality, one search instead of two.
- **The ceiling is in the labels, not only retrieval.** 7 questions miss in every
  configuration (hit@10 stays at 80%). Several look mislabeled, e.g. "How do I show an Enum
  drop-down for a parameter declared through Depends?" is labeled with the error-handling page.
  A label audit is the next step.
- **Answer pass understates quality.** The judge gives a correct "the docs don't cover this"
  a relevance of 3, which counts as a fail. 8–14 answers per run are that kind of honest
  partial answer, often on questions whose expected page doesn't really contain the answer.

## What broke and how I fixed it

1. **Code examples were missing from chunks.** FastAPI docs pull code in with
   `{* ../../docs_src/... *}` includes, so naive chunking dropped every example.
   The chunker now resolves includes, including `ln[...]` line ranges.
2. **Retrieval found the right page, but the model still refused.** In the first
   10-question run, 3 questions retrieved the expected page yet got "couldn't find this."
   The prompt said to refuse unless the excerpts fully answered the question, so the model
   gave up whenever they answered only part of it. I changed the prompt to answer what the
   excerpts support, cite it, and say what's missing. Answers stopped being all-or-nothing:
   the model now gives the documented part and states the gap.
3. **Hybrid search made top-1 ranking worse.** I expected keyword search to help with
   exact API names like `Depends`. It didn't, because Postgres full-text ranking has no IDF
   (see above). Instead of tuning it further, I measured the reranker separately and
   found it gave the gain hybrid didn't.
4. **The LLM judge's replies were being cut off.** With a 300-token output limit, longer
   explanations truncated the JSON, and unparseable replies counted as failures (8 of 40 in
   one run). Fixed with a larger limit, a shorter requested reason, automatic retries, and a
   `rejudge` script that re-scores a saved run without regenerating answers.
5. **The Cohere trial key's rate limit crashed eval runs.** Trial keys allow 10 rerank
   calls per minute, and the eval runs 4 questions in parallel. Added a client-side throttle
   (9 calls/min) plus retry with backoff. Side effect: latency from those runs isn't usable.

## Cost and latency

- **Cost per query:** about $0.0005 (claude-haiku-5-5 for answers plus embeddings), excluding
  reranking fees
- **Latency (no reranker):** p50 3.1 s, p95 5.7 s, end to end and not streamed. Most of it is
  LLM generation; retrieval is typically under 0.6 s.
- An admin page with live cost and p50/p95 is planned.

## Tradeoffs

- **pgvector instead of a dedicated vector database:** vectors, metadata, full-text search
  and app data share one Postgres, so there's nothing to keep in sync. At a few thousand
  chunks, a separate vector database adds cost without benefit.
- **Heading-based chunks instead of fixed size:** each chunk maps to one doc section,
  which gives clean citation anchors. Long sections are split at paragraph boundaries,
  never inside code.
- **Postgres full-text instead of true BM25:** it keeps everything in one database, but
  `ts_rank_cd` has no IDF. That turned out to matter (hybrid didn't help).
- **A hosted reranker (Cohere):** the biggest quality gain, at the cost of an extra
  network call and an outside dependency. The local `bge-reranker` is supported as a free
  alternative.
- **No LangChain or LlamaIndex:** the pipeline is a few hundred lines I can trace and
  debug step by step.
- **At 100x scale:** true BM25 (e.g. ParadeDB `pg_search`) if keyword search is revisited;
  tuned HNSW parameters; caching answers to repeated questions; a production reranker key
  or a self-hosted reranker on a GPU; streaming responses so latency is felt less.

## Run it locally
```bash
git clone <your repo> && cd FastAPI-RAG-app
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # add DATABASE_URL and API keys (OpenAI, Anthropic, Cohere)
git clone --filter=blob:none --sparse https://github.com/fastapi/fastapi.git data/fastapi
(cd data/fastapi && git sparse-checkout set docs/en docs_src)
python -m ingest.load           # chunk, embed, load
python -m uvicorn api.main:app --reload

# evaluation
python -m eval.run_eval                                          # retrieval only
python -m eval.run_eval --reranker cohere --judge --label "..."  # full judged run
python -m eval.run_eval --report                                 # results table
```