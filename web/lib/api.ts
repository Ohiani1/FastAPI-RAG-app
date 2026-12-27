import type { ChatMessage, Meta, Source } from "./types";

// Full URL (e.g. https://askdocs-api.onrender.com) or a same-origin path ("/api") when the site
// and API sit behind one proxy (CloudFront in production, nginx in docker-compose).
export const API_URL = (process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000").replace(/\/$/, "");

type StreamHandlers = {
  onSources: (sources: Source[]) => void;
  onToken: (text: string) => void;
  onDone: (data: {
    query_id: string | null;
    found: boolean;
    cited: number[];
    latency_ms: { retrieval?: number; first_token?: number | null; total?: number };
  }) => void;
};

const UNREACHABLE =
  "Couldn't reach the answer server. If the demo has been idle, it can take about a minute to wake up. Try again shortly.";

async function errorMessage(res: Response): Promise<string> {
  try {
    const body = await res.json();
    if (typeof body.detail === "string") return body.detail;
  } catch {
    /* not JSON */
  }
  return `The server returned an error (${res.status}). Try again in a moment.`;
}

/**
 * POST the question and read the Server-Sent Events stream.
 * EventSource only supports GET, so the stream is parsed by hand from fetch().
 */
export async function streamAnswer(
  question: string,
  history: ChatMessage[],
  handlers: StreamHandlers,
  signal: AbortSignal,
): Promise<void> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}/ask/stream`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question, history }),
      signal,
    });
  } catch (e) {
    if ((e as Error).name === "AbortError") throw e;
    throw new Error(UNREACHABLE);
  }
  if (!res.ok || !res.body) throw new Error(await errorMessage(res));

  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    let sep: number;
    while ((sep = buffer.indexOf("\n\n")) !== -1) {
      const frame = buffer.slice(0, sep);
      buffer = buffer.slice(sep + 2);
      let event = "message";
      let data = "";
      for (const line of frame.split("\n")) {
        if (line.startsWith("event: ")) event = line.slice(7);
        else if (line.startsWith("data: ")) data += line.slice(6);
      }
      if (!data) continue;
      const payload = JSON.parse(data);
      if (event === "sources") handlers.onSources(payload.sources);
      else if (event === "token") handlers.onToken(payload.text);
      else if (event === "done") handlers.onDone(payload);
      else if (event === "error") throw new Error(payload.message);
    }
  }
}

export async function sendFeedback(queryId: string, rating: 1 | -1, comment?: string): Promise<void> {
  const res = await fetch(`${API_URL}/feedback`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ query_id: queryId, rating, comment: comment || null }),
  });
  if (!res.ok) throw new Error(await errorMessage(res));
}

export async function fetchMeta(): Promise<Meta | null> {
  try {
    const res = await fetch(`${API_URL}/meta`);
    return res.ok ? await res.json() : null;
  } catch {
    return null;
  }
}

/** GET an admin endpoint. Throws "unauthorized" when the token is wrong. */
export async function adminGet<T>(path: string, token: string): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, { headers: { "X-Admin-Token": token } });
  } catch {
    throw new Error(UNREACHABLE);
  }
  if (res.status === 404) throw new Error("unauthorized");
  if (!res.ok) throw new Error(await errorMessage(res));
  return res.json();
}
