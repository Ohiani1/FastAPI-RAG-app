-- Safe to run repeatedly. ingest/load.py applies it automatically.
create extension if not exists vector;

create table if not exists chunks (
    id            text primary key,          -- page_path#anchor (+ ~n if a section was split)
    page_path     text not null,             -- tutorial/query-params.md
    title         text not null,             -- page H1
    heading_path  text not null,             -- "Query Parameters > Optional parameters"
    anchor        text not null default '',
    url           text not null,             -- full docs URL with #anchor
    content       text not null,             -- text that was embedded
    content_hash  text not null,             -- sha256 of content, for incremental re-embedding
    version       text not null,             -- FastAPI repo commit SHA
    embedding     vector(1536),              -- text-embedding-3-small
    -- Full-text search column, ready for hybrid (BM25-style) search later
    fts           tsvector generated always as
                  (to_tsvector('english', heading_path || ' ' || content)) stored,
    updated_at    timestamptz not null default now()
);

create index if not exists chunks_embedding_idx on chunks using hnsw (embedding vector_cosine_ops);
create index if not exists chunks_fts_idx on chunks using gin (fts);
create index if not exists chunks_page_idx on chunks (page_path);

-- One row per answered question: powers feedback, cost and latency tracking.
create table if not exists queries (
    id                uuid primary key,
    created_at        timestamptz not null default now(),
    question          text not null,
    history_messages  int not null default 0,
    answer            text not null,
    found             boolean not null,
    cited             jsonb not null default '[]',   -- cited sources (number, url, page)
    retrieved         jsonb not null default '[]',   -- all chunks sent to the LLM, with scores
    retrieval         text not null,                 -- e.g. "vector+cohere"
    model             text not null default '',
    embedding_tokens  int not null default 0,
    input_tokens      int not null default 0,
    output_tokens     int not null default 0,
    cost_usd          double precision not null default 0,
    retrieval_ms      int not null default 0,
    first_token_ms    int,                            -- time to first streamed token
    total_ms          int not null default 0
);
create index if not exists queries_created_idx on queries (created_at desc);

create table if not exists feedback (
    id          bigserial primary key,
    query_id    uuid not null references queries(id) on delete cascade,
    rating      smallint not null check (rating in (-1, 1)),
    comment     text,
    created_at  timestamptz not null default now()
);
create index if not exists feedback_query_idx on feedback (query_id);
