"use client";

import { useState } from "react";
import { sendFeedback } from "@/lib/api";

type State = "idle" | "explain" | "sending" | "saved" | "error";

function Thumb({ down = false }: { down?: boolean }) {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" aria-hidden="true" style={down ? { transform: "scaleY(-1)" } : undefined}>
      <path
        d="M7 10v11H3V10h4Zm2 11h8.3a2 2 0 0 0 2-1.6l1.4-7A2 2 0 0 0 18.7 10H14l.8-4.2A1.6 1.6 0 0 0 13.2 4L9 10v11Z"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinejoin="round"
      />
    </svg>
  );
}

export default function Feedback({ queryId }: { queryId: string }) {
  const [state, setState] = useState<State>("idle");
  const [rating, setRating] = useState<1 | -1 | null>(null);
  const [comment, setComment] = useState("");

  async function submit(r: 1 | -1, text?: string) {
    setState("sending");
    try {
      await sendFeedback(queryId, r, text);
      setState("saved");
    } catch {
      setState("error");
    }
  }

  if (state === "saved") return <p className="feedback-note">Feedback saved. Thanks.</p>;

  return (
    <div className="feedback">
      {state !== "explain" && (
        <div className="feedback-row">
          <span>Was this answer useful?</span>
          <button
            type="button"
            className={`thumb${rating === 1 ? " is-on" : ""}`}
            aria-label="Yes, useful"
            disabled={state === "sending"}
            onClick={() => {
              setRating(1);
              submit(1);
            }}
          >
            <Thumb />
          </button>
          <button
            type="button"
            className={`thumb${rating === -1 ? " is-on" : ""}`}
            aria-label="No, not useful"
            disabled={state === "sending"}
            onClick={() => {
              setRating(-1);
              setState("explain");
            }}
          >
            <Thumb down />
          </button>
          {state === "error" && <span className="feedback-error">Couldn&apos;t save feedback. Try again.</span>}
        </div>
      )}
      {state === "explain" && (
        <form
          className="feedback-form"
          onSubmit={(e) => {
            e.preventDefault();
            submit(-1, comment.trim());
          }}
        >
          <label htmlFor={`fb-${queryId}`}>What was wrong? (optional)</label>
          <textarea
            id={`fb-${queryId}`}
            rows={2}
            maxLength={1000}
            value={comment}
            onChange={(e) => setComment(e.target.value)}
            placeholder="Wrong section, missing detail, made something up…"
          />
          <div className="feedback-actions">
            <button type="submit" className="btn-small">
              Send feedback
            </button>
            <button type="button" className="btn-link" onClick={() => setState("idle")}>
              Cancel
            </button>
          </div>
        </form>
      )}
    </div>
  );
}
