"use client";

import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

type Props = {
  turnId: string;
  text: string;
  sourceCount: number;
  activeCite: number | null;
  onCite: (n: number | null) => void;
};

/** Turn [n] markers into links (#cite-n), leaving code blocks and inline code alone. */
function linkCitations(text: string, max: number): string {
  return text
    .split(/(```[\s\S]*?```|`[^`\n]*`)/g)
    .map((part, i) =>
      i % 2 === 1
        ? part
        : part.replace(/\[(\d+)\]/g, (m, n) => (Number(n) >= 1 && Number(n) <= max ? `[${n}](#cite-${n})` : m)),
    )
    .join("");
}

/** Scroll to the source card: the side panel on wide screens, the inline list on narrow ones. */
function revealSource(turnId: string, n: number) {
  const panel = document.getElementById(`source-${n}`);
  const target = panel && panel.offsetParent !== null ? panel : document.getElementById(`t${turnId}-source-${n}`);
  target?.scrollIntoView({ block: "nearest", behavior: "smooth" });
}

export default function AnswerBody({ turnId, text, sourceCount, activeCite, onCite }: Props) {
  return (
    <div className="answer-body">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          a({ href, children }) {
            if (href?.startsWith("#cite-")) {
              const n = Number(href.slice(6));
              return (
                <button
                  type="button"
                  className={`cite${activeCite === n ? " is-active" : ""}`}
                  aria-label={`Source ${n}`}
                  onMouseEnter={() => onCite(n)}
                  onMouseLeave={() => onCite(null)}
                  onFocus={() => onCite(n)}
                  onBlur={() => onCite(null)}
                  onClick={() => revealSource(turnId, n)}
                >
                  {n}
                </button>
              );
            }
            return (
              <a href={href} target="_blank" rel="noreferrer">
                {children}
              </a>
            );
          },
        }}
      >
        {linkCitations(text, sourceCount)}
      </ReactMarkdown>
    </div>
  );
}
