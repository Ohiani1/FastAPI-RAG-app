"use client";

import { useCallback, useEffect, useState } from "react";
import { adminGet } from "@/lib/api";
import type { FeedbackRow, QueryRow, UsageStats } from "@/lib/types";
import DailyChart from "./DailyChart"

const RANGES = [1, 7, 30, 90];
const TOKEN_KEY = "askdocs-admin-token";

function readToken(): string {
  try {
    return sessionStorage.getItem(TOKEN_KEY) || "";
  } catch {
    return "";
  }
}

function saveToken(t: string) {
  try {
    if (t) sessionStorage.setItem(TOKEN_KEY, t);
    else sessionStorage.removeItem(TOKEN_KEY);
  } catch {
    /* storage unavailable: keep the token in memory only */
  }
}

const fmtMs = (v: number | null) =>
  v === null || v === undefined ? "–" : v >= 1000 ? `${(v / 1000).toFixed(1)} s` : `${Math.round(v)} ms`;

const fmtUsd = (v: number | null) => {
  if (v === null || v === undefined) return "–";
  if (v === 0) return "$0";
  return v < 0.01 ? `$${v.toFixed(5)}` : `$${v.toFixed(2)}`;
};

const fmtPct = (v: number | null) => (v === null || v === undefined ? "–" : `${Math.round(v * 100)}%`);

const fmtTime = (iso: string) =>
  new Date(iso).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });

function Stat({ label, value, note }: { label: string; value: string; note?: string }) {
  return (
    <div className="stat">
      <p className="stat-value">{value}</p>
      <p className="stat-label">{label}</p>
      {note && <p className="stat-note">{note}</p>}
    </div>
  );
}

export default function Admin() {
  const [token, setToken] = useState("");
  const [draft, setDraft] = useState("");
  const [days, setDays] = useState(7);
  const [stats, setStats] = useState<UsageStats | null>(null);
  const [queries, setQueries] = useState<QueryRow[]>([]);
  const [feedback, setFeedback] = useState<FeedbackRow[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  useEffect(() => setToken(readToken()), []);

  const load = useCallback(async () => {
    if (!token) return;
    setLoading(true);
    setError("");
    try {
      const [s, q, f] = await Promise.all([
        adminGet<UsageStats>(`/admin/stats?days=${days}`, token),
        adminGet<QueryRow[]>("/admin/queries?limit=25", token),
        adminGet<FeedbackRow[]>("/admin/feedback?limit=25", token),
      ]);
      setStats(s);
      setQueries(q);
      setFeedback(f);
    } catch (e) {
      const msg = (e as Error).message;
      if (msg === "unauthorized") {
        saveToken("");
        setToken("");
        setError("That admin token wasn't accepted. Check ADMIN_TOKEN on the API and try again.");
      } else {
        setError(msg);
      }
    } finally {
      setLoading(false);
    }
  }, [token, days]);

  useEffect(() => {
    load();
  }, [load]);

  if (!token) {
    return (
      <div className="admin">
        <header className="masthead">
          <div>
            <h1>Admin</h1>
            <p className="masthead-sub">Cost, latency and feedback for Ask the FastAPI docs.</p>
          </div>
        </header>
        <form
          className="admin-login"
          onSubmit={(e) => {
            e.preventDefault();
            saveToken(draft.trim());
            setToken(draft.trim());
          }}
        >
          <label htmlFor="token">Admin token</label>
          <input id="token" type="password" autoComplete="off" value={draft} onChange={(e) => setDraft(e.target.value)} />
          <button type="submit" className="btn-small" disabled={!draft.trim()}>
            Open dashboard
          </button>
          {error && <p className="admin-error" role="alert">{error}</p>}
          <p className="admin-hint">The token is the API&apos;s ADMIN_TOKEN. It&apos;s kept in this browser tab only.</p>
        </form>
      </div>
    );
  }

  const fbTotal = stats ? stats.feedback.up + stats.feedback.down : 0;

  return (
    <div className="admin">
      <header className="masthead">
        <div>
          <h1>Admin</h1>
          <p className="masthead-sub">Cost, latency and feedback for Ask the FastAPI docs.</p>
        </div>
        <div className="masthead-side">
          <a className="btn-link" href="/">Back to the assistant</a>
          <button type="button" className="btn-link" onClick={() => { saveToken(""); setToken(""); }}>
            Sign out
          </button>
        </div>
      </header>

      <main className="admin-main">
        <div className="admin-controls" role="group" aria-label="Time range">
          {RANGES.map((d) => (
            <button key={d} type="button" className={`range${d === days ? " is-on" : ""}`} aria-pressed={d === days}
                    onClick={() => setDays(d)}>
              {d === 1 ? "24 hours" : `${d} days`}
            </button>
          ))}
          {loading && <span className="admin-loading">Loading…</span>}
        </div>

        {error && <p className="admin-error" role="alert">{error}</p>}

        {stats && (
          <>
            <section className="stats" aria-label="Summary">
              <Stat label="Cost per answer" value={fmtUsd(stats.cost_per_query_usd)}
                    note={stats.prices_configured ? `${fmtUsd(stats.cost_total_usd)} in total`
                      : "LLM prices aren't set on the API, so this only counts embeddings."} />
              <Stat label="Full answer, median (p50)" value={fmtMs(stats.latency_ms.p50)}
                    note={`p95 ${fmtMs(stats.latency_ms.p95)}`} />
              <Stat label="First word, median" value={fmtMs(stats.latency_ms.first_token_p50)}
                    note={`p95 ${fmtMs(stats.latency_ms.first_token_p95)}`} />
              <Stat label="Questions" value={String(stats.queries)}
                    note={`${fmtPct(stats.not_found_rate)} answered "not in the docs"`} />
              <Stat label="Rated useful" value={fbTotal ? fmtPct(stats.feedback.up / fbTotal) : "–"}
                    note={`${stats.feedback.up} up, ${stats.feedback.down} down`} />
            </section>

            <section className="admin-section">
              <h2>Questions per day (UTC)</h2>
              <DailyChart daily={stats.daily} fmtMs={fmtMs} fmtUsd={fmtUsd} />
            </section>
          </>
        )}

        <section className="admin-section">
          <h2>Recent feedback</h2>
          {feedback.length === 0 ? (
            <p className="admin-empty">No feedback yet.</p>
          ) : (
            <ul className="fb-list">
              {feedback.map((f) => (
                <li key={`${f.query_id}-${f.created_at}`} className={f.rating === -1 ? "is-down" : "is-up"}>
                  <p className="fb-meta">
                    <span className="fb-rating">{f.rating === 1 ? "Useful" : "Not useful"}</span>
                    <time dateTime={f.created_at}>{fmtTime(f.created_at)}</time>
                  </p>
                  <p className="fb-question">{f.question}</p>
                  {f.comment && <p className="fb-comment">“{f.comment}”</p>}
                  <details>
                    <summary>Answer</summary>
                    <p className="fb-answer">{f.answer}</p>
                  </details>
                </li>
              ))}
            </ul>
          )}
        </section>

        <section className="admin-section">
          <h2>Recent questions</h2>
          {queries.length === 0 ? (
            <p className="admin-empty">No questions yet.</p>
          ) : (
            <div className="table-wrap">
              <table className="q-table">
                <thead>
                  <tr>
                    <th>When</th><th>Question</th><th>Result</th><th className="num">First word</th>
                    <th className="num">Total</th><th className="num">Tokens</th><th className="num">Cost</th>
                  </tr>
                </thead>
                <tbody>
                  {queries.map((q) => (
                    <tr key={q.query_id}>
                      <td className="nowrap">{fmtTime(q.created_at)}</td>
                      <td className="q-text">{q.question}</td>
                      <td>
                        {q.found ? "Answered" : "Not in docs"}
                        {q.rating === 1 && ", rated useful"}
                        {q.rating === -1 && ", rated not useful"}
                      </td>
                      <td className="num">{fmtMs(q.first_token_ms)}</td>
                      <td className="num">{fmtMs(q.total_ms)}</td>
                      <td className="num">{(q.input_tokens + q.output_tokens).toLocaleString()}</td>
                      <td className="num">{fmtUsd(q.cost_usd)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </main>
    </div>
  );
}
