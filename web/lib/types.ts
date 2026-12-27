export type Source = {
  number: number;
  id: string;
  page_path: string;
  heading_path: string;
  url: string;
  similarity: number;
  score: number;
};

export type TurnStatus = "retrieving" | "streaming" | "done" | "error";

export type Turn = {
  id: string;
  question: string;
  answer: string;
  status: TurnStatus;
  sources: Source[];
  cited: number[];
  found: boolean;
  queryId: string | null;
  error?: string;
  latencyMs?: { retrieval?: number; first_token?: number | null; total?: number };
};

export type ChatMessage = { role: "user" | "assistant"; content: string };

export type Meta = {
  docs_version: string | null;
  chunks: number;
  pages: number;
  retrieval: string;
};

export type DailyStats = { day: string; queries: number; cost_usd: number; p50_ms: number | null; p95_ms: number | null };

export type UsageStats = {
  days: number;
  queries: number;
  cost_total_usd: number;
  cost_per_query_usd: number | null;
  latency_ms: {
    p50: number | null;
    p95: number | null;
    first_token_p50: number | null;
    first_token_p95: number | null;
    retrieval_avg: number | null;
  };
  tokens: { input: number; output: number };
  not_found_rate: number | null;
  feedback: { up: number; down: number };
  prices_configured: boolean;
  daily: DailyStats[];
};

export type QueryRow = {
  query_id: string;
  created_at: string;
  question: string;
  found: boolean;
  retrieval: string;
  model: string;
  input_tokens: number;
  output_tokens: number;
  cost_usd: number;
  retrieval_ms: number;
  first_token_ms: number | null;
  total_ms: number;
  rating: 1 | -1 | null;
};

export type FeedbackRow = {
  created_at: string;
  rating: 1 | -1;
  comment: string | null;
  query_id: string;
  question: string;
  answer: string;
  found: boolean;
};
