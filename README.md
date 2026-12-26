# Ask the FastAPI Docs

[![CI](https://github.com/<your-github-user>/FastAPI-RAG-app/actions/workflows/ci.yml/badge.svg)](https://github.com/<your-github-user>/FastAPI-RAG-app/actions/workflows/ci.yml)

A support assistant that answers FastAPI questions using only the official documentation,
cites the exact doc section for every claim, and says "I couldn't find this in the docs"
instead of guessing. Built for developers who'd otherwise dig through docs pages and GitHub Discussions.

> **Status:** deployed on AWS (Docker on EC2 behind CloudFront), with CI that runs the tests
> and the retrieval eval on every push, and an admin page for cost, latency and feedback.

**Live demo:** https://<your-distribution>.cloudfront.net

## How it works

```
FastAPI repo (docs/en + docs_src)
  -> ingest: resolve code includes, clean MkDocs markup, chunk at H2/H3 headings
  -> embed (text-embedding-3-small) -> Postgres + pgvector (Supabase)

Browser (Next.js on S3)              FastAPI in Docker (EC2)              Postgres (Supabase)
  question + last 3 turns  ------->  POST /api/ask/stream   (via CloudFront)
                                      embed question (+ previous question for follow-ups)
                                      retrieve top chunks  <----------->  chunks (pgvector)
                                      (optional) rerank with Cohere
                                      off-topic gate (best similarity < 0.30 -> "not in docs")
  sources panel      <--- sources ---
  streaming answer   <--- tokens ---  LLM with numbered excerpts
  citation chips     <--- done ------ citations, latency  ------------->  queries (log)
  thumbs up / down   ------------->  POST /api/feedback  -------------->  feedback
  admin page         <------------->  GET /api/admin/stats  <---------->  queries + feedback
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
questions are correctly declined. Hand spot-checks: agreed with the judge on [X/10] verdicts.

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

Five of the twelve failures in the [full log](docs/what-broke.md):

1. **Code examples were missing from chunks.** FastAPI docs pull code in with
   `{* ../../docs_src/... *}` includes, so naive chunking dropped every example.
   The chunker now resolves includes, including `ln[...]` line ranges.
2. **A page-level "hit" hid a chunk-level miss.** For "What status code does FastAPI return
   when the body is too large?", the right page was in the top 6, but not the section that
   says 413, so the answer said the docs don't cover it. The reranker put that section
   first, and across the set lifted hit@1 from 58% to 70% and answer pass from 68% to 75%.
3. **The LLM judge's replies were being cut off.** With a 300-token output limit, long
   explanations truncated the JSON, and unparseable replies counted as failures (8 of 40
   in one run). Fixed with a larger limit, retries, an error count in every run, and a
   `rejudge` script; the hybrid run went from 45% to 57% after re-judging.
4. **A similarity threshold for "I don't know" would have blocked real questions.**
   Unanswerable questions scored 0.42–0.58 and answerable ones as low as 0.37, so a cutoff
   that caught 8 of 9 unanswerable questions also blocked 12 of 40 real ones. The prompt
   already declined all 9, so the threshold is only a floor (0.30) for off-topic questions.
5. **A CORS error that wasn't about CORS.** The deployed site reported a missing
   `Access-Control-Allow-Origin` header, but `curl` showed `x-render-routing: no-server`:
   the frontend was calling the wrong API URL. Browsers report any failed preflight as
   CORS. Now the site and API share one origin behind CloudFront, so there's no CORS at all.

## Cost and latency

- **Cost per query:** about $0.0005 (claude-haiku-5-5 for answers plus embeddings), excluding
  reranking fees
- **Latency (eval, no reranker):** p50 3.1 s, p95 5.7 s for the complete answer. Most of it
  is LLM generation; retrieval is typically under 0.6 s. In the app the answer streams, so
  text starts appearing before it's complete; time to first token is logged for every query.
- **Live numbers:** every answer is logged with tokens, cost, time to first token and total
  time. The admin page (`/admin/`, behind a token) shows cost per answer, p50/p95 latency,
  daily volume, the "not in the docs" rate and recent feedback for any period.
- **Hosting:** about $13 a month on AWS (t3.micro, Elastic IP, disk; CloudFront and S3 cost
  cents at demo traffic). See [docs/deploy-aws.md](docs/deploy-aws.md).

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
- **Static frontend on the same origin:** the Next.js app is exported as static files in S3,
  and CloudFront sends `/api/*` to the API, so there's no frontend server and no CORS. The
  API has a per-IP rate limit (20 questions per 10 minutes), keyed on CloudFront's viewer
  address so it can't be dodged with a forged `X-Forwarded-For`.
- **One EC2 instance instead of ECS or a load balancer:** App Runner closed to new customers
  in 2026, and ECS Express Mode's load balancer would cost more than the instance. The trade
  is a few seconds of downtime per deploy and no automatic failover, which is fine for a demo.
- **No LangChain or LlamaIndex:** the pipeline is a few hundred lines I can trace and
  debug step by step.
- **At 100x scale:** true BM25 (e.g. ParadeDB `pg_search`) if keyword search is revisited;
  tuned HNSW parameters; caching answers to repeated questions; a production reranker key
  or a self-hosted reranker on a GPU; a shared rate limiter (e.g. Redis) instead of the
  in-memory one, so limits hold across multiple API instances.

## Run it locally

**With Docker** (Postgres + pgvector, the API and the frontend):

```bash
git clone <your repo> && cd FastAPI-RAG-app
cp .env.example .env            # add your OpenAI and Anthropic keys
docker compose up --build -d    # http://localhost:3000, admin at /admin/
docker compose --profile tools run --rm tools ./scripts/fetch_docs.sh
docker compose --profile tools run --rm tools python -m ingest.load
docker compose --profile tools run --rm tools python -m eval.run_eval
```

**Without Docker:**

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt -r requirements-dev.txt
cp .env.example .env            # add DATABASE_URL and API keys
./scripts/fetch_docs.sh         # FastAPI docs at the commit in .docs-commit
python -m ingest.load           # chunk, embed, load
python -m uvicorn api.main:app --reload            # API on http://localhost:8000
cd web && cp .env.example .env.local && npm install && npm run dev   # http://localhost:3000

pytest                                                           # unit tests
python -m eval.run_eval                                          # retrieval eval
python -m eval.run_eval --reranker cohere --judge --label "..."  # full judged run
python -m eval.run_eval --report                                 # results table
```

## CI and deployment

- **CI** (`.github/workflows/ci.yml`, every push and pull request): unit tests, frontend
  typecheck and build, all three Docker images built and the API container smoke-tested,
  and the retrieval eval against a fresh pgvector database with the pinned docs. The eval
  fails the build if hit@5 drops below 70% or MRR below 0.60, and posts its results table
  on the run's summary page.
- **Judged eval** (`eval-judged.yml`): the full eval with the LLM judge, started by hand
  because it costs real API credits.
- **Deploy** (`deploy.yml`, after CI passes on `main`): builds the API image and pushes it to
  ECR, restarts the container on EC2 through SSM Run Command, uploads the site to S3,
  invalidates CloudFront, and checks the live URL. AWS access uses GitHub's OIDC token
  (no stored AWS keys), and the infrastructure is one CloudFormation template
  (`infra/aws.yaml`). Step-by-step setup: [docs/deploy-aws.md](docs/deploy-aws.md).

The public demo runs **vector search without the reranker**: the Cohere trial key is
rate-limited and not meant for production use. With a production key, setting
`RERANKER=cohere` switches the demo to the best-scoring setup from the evaluation.
