"use client";

import { useEffect, useRef, useState } from "react";
import { fetchMeta, streamAnswer } from "@/lib/api";
import type { ChatMessage, Meta, Turn } from "@/lib/types";
import AnswerBody from "./AnswerBody";
import Feedback from "./Feedback";
import SourceList from "./SourceList";

// Real questions from the eval set, picked to show different parts of the docs.
const EXAMPLES = [
  "Why does my /users/me endpoint get matched by /users/{user_id}?",
  "How do I limit the request body size, with a bigger limit for an upload router?",
  "How do I stream Server-Sent Events to a browser?",
  "How do I apply authentication to every route in an APIRouter?",
];

const HISTORY_TURNS = 3;

function newId() {
  return Math.random().toString(36).slice(2, 10);
}

export default function Chat() {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const [activeCite, setActiveCite] = useState<{ turn: string; n: number } | null>(null);
  const [meta, setMeta] = useState<Meta | null>(null);
  const [announce, setAnnounce] = useState("");
  const abortRef = useRef<AbortController | null>(null);
  const endRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLTextAreaElement | null>(null);

  useEffect(() => {
    fetchMeta().then(setMeta);
  }, []);

  useEffect(() => {
    endRef.current?.scrollIntoView({ block: "end" });
  }, [turns.length]);

  const panelTurn = turns.find((t) => t.id === selected) ?? turns[turns.length - 1];

  function update(id: string, patch: Partial<Turn> | ((t: Turn) => Partial<Turn>)) {
    setTurns((all) => all.map((t) => (t.id === id ? { ...t, ...(typeof patch === "function" ? patch(t) : patch) } : t)));
  }

  async function ask(question: string) {
    const q = question.trim();
    if (!q || busy) return;

    // Earlier finished turns become the conversation history for follow-ups.
    const history: ChatMessage[] = turns
      .filter((t) => t.status === "done")
      .slice(-HISTORY_TURNS)
      .flatMap((t) => [
        { role: "user" as const, content: t.question },
        { role: "assistant" as const, content: t.answer },
      ]);

    const id = newId();
    setTurns((all) => [
      ...all,
      { id, question: q, answer: "", status: "retrieving", sources: [], cited: [], found: true, queryId: null },
    ]);
    setSelected(null);
    setInput("");
    setBusy(true);
    setAnnounce("");

    const controller = new AbortController();
    abortRef.current = controller;
    try {
      await streamAnswer(
        q,
        history,
        {
          onSources: (sources) => update(id, { sources, status: "streaming" }),
          onToken: (text) => update(id, (t) => ({ answer: t.answer + text, status: "streaming" })),
          onDone: (d) => {
            update(id, { status: "done", found: d.found, cited: d.cited, queryId: d.query_id, latencyMs: d.latency_ms });
            setAnnounce("Answer ready.");
          },
        },
        controller.signal,
      );
    } catch (e) {
      const err = e as Error;
      if (err.name === "AbortError") {
        update(id, (t) => ({ status: "done", answer: t.answer || "Stopped.", found: t.answer.length > 0 }));
      } else {
        update(id, { status: "error", error: err.message });
      }
    } finally {
      setBusy(false);
      abortRef.current = null;
      inputRef.current?.focus();
    }
  }

  function reset() {
    abortRef.current?.abort();
    setTurns([]);
    setSelected(null);
    setActiveCite(null);
    inputRef.current?.focus();
  }

  const docsCommit = meta?.docs_version?.slice(0, 7);

  return (
    <div className="shell">
      <header className="masthead">
        <div>
          <h1>Ask the FastAPI docs</h1>
          <p className="masthead-sub">
            Answers come only from the official documentation, with a link to every section they use.
          </p>
        </div>
        <div className="masthead-side">
          {meta && (
            <p className="masthead-meta">
              {meta.pages} pages indexed from commit <code>{docsCommit}</code>
            </p>
          )}
          {turns.length > 0 && (
            <button type="button" className="btn-link" onClick={reset}>
              New conversation
            </button>
          )}
        </div>
      </header>

      <div className="workspace">
        <main className="conversation" aria-busy={busy}>
          {turns.length === 0 ? (
            <section className="empty">
              <h2>What are you trying to do in FastAPI?</h2>
              <p>Ask a question in your own words. Some questions people have asked:</p>
              <ul className="examples">
                {EXAMPLES.map((ex) => (
                  <li key={ex}>
                    <button type="button" onClick={() => ask(ex)}>
                      {ex}
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          ) : (
            <ol className="turns">
              {turns.map((t) => {
                const isPanel = panelTurn?.id === t.id;
                const cite = activeCite?.turn === t.id ? activeCite.n : null;
                const onCite = (n: number | null) => {
                  setActiveCite(n === null ? null : { turn: t.id, n });
                  if (n !== null) setSelected(t.id);
                };
                return (
                  <li key={t.id} className={`turn${isPanel ? " is-panel" : ""}`}>
                    <p className="question">{t.question}</p>

                    {t.status === "retrieving" && <p className="status">Searching the docs…</p>}

                    {t.status === "error" && (
                      <div className="answer is-error" role="alert">
                        <p>{t.error}</p>
                        <button type="button" className="btn-small" onClick={() => ask(t.question)}>
                          Ask again
                        </button>
                      </div>
                    )}

                    {(t.status === "streaming" || t.status === "done") && (
                      <div className={`answer${t.status === "done" && !t.found ? " is-notfound" : ""}`}>
                        <AnswerBody
                          turnId={t.id}
                          text={t.answer}
                          sourceCount={t.sources.length}
                          activeCite={cite}
                          onCite={onCite}
                        />
                        {t.status === "streaming" && <span className="caret" aria-hidden="true" />}
                      </div>
                    )}

                    {t.status === "done" && (
                      <>
                        <details className="inline-sources">
                          <summary>Sources ({t.cited.length || t.sources.length})</summary>
                          <SourceList
                            sources={t.sources}
                            cited={t.cited}
                            done
                            activeCite={cite}
                            onCite={onCite}
                            idPrefix={`t${t.id}-`}
                          />
                        </details>
                        <div className="turn-foot">
                          {t.queryId && <Feedback queryId={t.queryId} />}
                          {!isPanel && t.sources.length > 0 && (
                            <button type="button" className="btn-link panel-toggle" onClick={() => setSelected(t.id)}>
                              Show sources
                            </button>
                          )}
                        </div>
                      </>
                    )}
                  </li>
                );
              })}
            </ol>
          )}
          <div ref={endRef} />

          <form
            className="composer"
            onSubmit={(e) => {
              e.preventDefault();
              ask(input);
            }}
          >
            <label htmlFor="question" className="visually-hidden">
              Your question
            </label>
            <textarea
              id="question"
              ref={inputRef}
              rows={2}
              maxLength={2000}
              value={input}
              placeholder={turns.length ? "Ask a follow-up…" : "e.g. How do I add a dependency to every route?"}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  ask(input);
                }
              }}
            />
            {busy ? (
              <button type="button" className="btn" onClick={() => abortRef.current?.abort()}>
                Stop
              </button>
            ) : (
              <button type="submit" className="btn" disabled={!input.trim()}>
                Ask
              </button>
            )}
          </form>
          <p className="visually-hidden" aria-live="polite">
            {announce}
          </p>
        </main>

        <aside className="panel" aria-label="Sources for the selected answer">
          <h2 className="panel-title">Sources</h2>
          {panelTurn && panelTurn.sources.length > 0 ? (
            <>
              <p className="panel-for">For: {panelTurn.question}</p>
              <SourceList
                sources={panelTurn.sources}
                cited={panelTurn.cited}
                done={panelTurn.status === "done"}
                activeCite={activeCite?.turn === panelTurn.id ? activeCite.n : null}
                onCite={(n) => setActiveCite(n === null ? null : { turn: panelTurn.id, n })}
              />
            </>
          ) : (
            <p className="panel-empty">
              The doc sections behind each answer appear here. Hover a number in an answer to find its section.
            </p>
          )}
        </aside>
      </div>
    </div>
  );
}
