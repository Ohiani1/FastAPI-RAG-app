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
