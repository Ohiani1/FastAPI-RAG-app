# Ask the FastAPI Docs

A support assistant that answers FastAPI questions using only the official documentation,
cites the exact doc section for every claim, and says "I couldn't find this in the docs"
instead of guessing. Built for developers who'd otherwise dig through docs pages and GitHub Discussions.

> **Status:** working end to end: ingestion, retrieval, streaming answers with citations,
> feedback, and a public demo. Next up: admin page for cost, latency and feedback.

**Live demo:** https://askdocs-web.onrender.com  (free hosting: the first question after a
quiet period can take about a minute while the API wakes up)

## How it works

```
FastAPI repo (docs/en + docs_src)
  -> ingest: resolve code includes, clean MkDocs markup, chunk at H2/H3 headings
  -> embed (text-embedding-3-small) -> Postgres + pgvector (Supabase)

Browser (Next.js, static)            FastAPI (Render)                     Postgres
  question + last 3 turns  ------->  POST /ask/stream
                                      embed question (+ previous question for follow-ups)
                                      retrieve top chunks  <----------->  chunks (pgvector)
                                      (optional) rerank with Cohere
                                      off-topic gate (best similarity < 0.30 -> "not in docs")
  sources panel      <--- sources ---
  streaming answer   <--- tokens ---  LLM with numbered excerpts
  citation chips     <--- done ------ citations, latency  ------------->  queries (log)
  thumbs up / down   ------------->  POST /feedback  ------------------>  feedback
```
- 144 docs pages -> 1,056 heading-based chunks (~248k tokens; full embedding cost about $0.005)
- Each chunk stores page, heading path, URL with anchor, and the docs commit SHA
- Re-ingestion is incremental: only chunks whose content hash changed get re-embedded
- Answers stream token by token over Server-Sent Events; the sources arrive first, so the
  panel fills before the answer starts
- Every answer is logged (question, cited sections, tokens, cost, time to first token, total
  time) and linked to its thumbs up/down feedback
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
questions are correctly declined. Hand spot-checks: agreed with the judge on [10/10] verdicts.

### Results

All runs use the same 40 answerable + 9 unanswerable questions, top 6 chunks sent to the
LLM (claude-haiku-5-5).

| Run | Retrieval | Questions | hit@5 | hit@10 | MRR | Answer pass | Groundedness | Correct declines | Cost/query | p50 | p95 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| baseline: vector-only, heading chunks | vector | 40+9 | 75% | 80% | 0.65 | 68% | 4.55 | 100% | $0.0005 | 3,101 ms | 5,740 ms |
| hybrid (RRF) | hybrid | 40+9 | 75% | 80% | 0.61 | 57% | 4.58 | 100% | $0.0006 | 3,225 ms | 6,198 ms |
| hybrid + Cohere rerank | hybrid+cohere | 40+9 | 80% | 80% | 0.74 | 72% | 4.62 | 100% | $0.0006 | n/a† | n/a† |
| vector + Cohere rerank | vector+cohere | 40+9 | 80% | 80% | 0.74 | 75% | 4.55 | 100% | $0.0006 | n/a† | n/a† |

† Cohere runs used a rate-limited trial key, so their measured latency (~25 s) is mostly
throttling and doesn't reflect real latency. Cost excludes Cohere fees (free on the trial key).

### What the experiments showed

- **Hybrid search alone didn't help.** hit@5 stayed at 75%, MRR dropped from 0.65 to 0.61,
  and answer pass fell from 68% to 57%. Postgres full-text ranking (`ts_rank_cd`) has no IDF,
  so in natural-language questions the common words ("request", "parameter", "response")
  weigh as much as the distinctive ones, and fusing that weaker ranking pushed some good
  vector results down.
- **The reranker was the real gain.** hit@1 went from 58% to 70%, MRR from 0.65 to 0.74, and
  answer pass from 68% to 75%. Example: for "What status code does FastAPI return when the
  body is too large?", the right page was at rank 5 in the hybrid run, but the chunk with the
  answer wasn't in the 6 sent to the LLM, so it answered "the docs don't say." After
  reranking, that chunk was first and the answer was "413 Content Too Large" with a correct
  citation.
- **Hybrid + rerank = vector + rerank** on retrieval, and vector + rerank scored slightly
  higher on answers, so the best setup is **vector + Cohere rerank**: same retrieval quality,
  one search instead of two.
- **The ceiling is in the labels, not only retrieval.** 7 questions miss in every
  configuration (hit@10 stays at 80%). Several look mislabeled, e.g. "How do I show an Enum
  drop-down for a parameter declared through Depends?" is labeled with the error-handling page.
  A label audit is the next step.
- **Answer pass understates quality.** The judge gives a correct "the docs don't cover this"
  a relevance of 3, which counts as a fail. Around 8–14 answers per run are that kind of
  honest partial answer, often on questions whose expected page doesn't really contain the
  answer.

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
6. **A similarity threshold for "I don't know" would have blocked real questions.** The
   plan was to refuse when the best chunk's cosine similarity is low. On the eval set, the
   two groups overlap: unanswerable questions scored 0.42–0.58, and answerable ones went as
   low as 0.37. A cutoff of 0.55 would catch 8 of 9 unanswerable questions but block 12 of 40
   answerable ones. The prompt already declined all 9 unanswerable questions, so the
   threshold is now only a floor (0.30) that skips the LLM call for clearly off-topic
   questions. `eval/calibrate_threshold.py` shows this tradeoff for any run, and now that
   reranker scores are logged, it can test a threshold on those too.

## Cost and latency

- **Cost per query:** about $0.0005 (claude-haiku-5-5 for answers plus embeddings), excluding
  reranking fees
- **Latency (eval, no reranker):** p50 3.1 s, p95 5.7 s for the complete answer. Most of it
  is LLM generation; retrieval is typically under 0.6 s. In the app the answer streams, so
  text starts appearing before it's complete; time to first token is logged for every query.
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
- **Follow-up questions:** a follow-up like "and for routers?" is retrieved together with
  the previous question instead of being rewritten by an LLM. It costs nothing extra; an
  LLM rewrite would handle topic changes better at the cost of another call per question.
- **Static frontend:** the Next.js app is exported as static files and calls the API
  directly, so it's free to host and has no server of its own. The API has a per-IP rate
  limit (20 questions per 10 minutes) because a public demo spends real API credits.
- **No LangChain or LlamaIndex:** the pipeline is a few hundred lines I can trace and
  debug step by step.
- **At 100x scale:** true BM25 (e.g. ParadeDB `pg_search`) if keyword search is revisited;
  tuned HNSW parameters; caching answers to repeated questions; a production reranker key
  or a self-hosted reranker on a GPU; a shared rate limiter (e.g. Redis) instead of the
  in-memory one, so limits hold across multiple API instances.

## Run it locally

```bash
git clone <your repo> && cd FastAPI-RAG-app
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env            # add DATABASE_URL and API keys (OpenAI, Anthropic, Cohere)
git clone --filter=blob:none --sparse https://github.com/fastapi/fastapi.git data/fastapi
(cd data/fastapi && git sparse-checkout set docs/en docs_src)
python -m ingest.load           # chunk, embed, load
python -m uvicorn api.main:app --reload            # API on http://localhost:8000

# in a second terminal
cd web && cp .env.example .env.local && npm install && npm run dev   # http://localhost:3000

# evaluation
python -m eval.run_eval                                          # retrieval only
python -m eval.run_eval --reranker cohere --judge --label "..."  # full judged run
python -m eval.run_eval --report                                 # results table
```

## Deploy

`render.yaml` defines both services, so Render can create them in one step (New ->
Blueprint). The API is a free Python web service; the frontend is a free static site.
Feedback can be reviewed with `GET /admin/feedback` and the `X-Admin-Token` header.

The public demo runs **vector search without the reranker**: the Cohere trial key is
rate-limited and not meant for production use. With a production key, setting
`RERANKER=cohere` switches the demo to the best-scoring setup from the evaluation.