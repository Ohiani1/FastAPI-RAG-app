"use client";

import type { Source } from "@/lib/types";

type Props = {
  sources: Source[];
  cited: number[];
  done: boolean;
  activeCite: number | null;
  onCite: (n: number | null) => void;
  idPrefix?: string;
};

/** Doc headings contain Markdown: render `code` and drop *emphasis* markers. */
function Heading({ text }: { text: string }) {
  return (
    <>
      {text.split(/(`[^`]+`)/g).map((part, i) =>
        part.startsWith("`") && part.endsWith("`") ? (
          <code key={i}>{part.slice(1, -1)}</code>
        ) : (
          <span key={i}>{part.replace(/(\*\*|\*)(\S[^*]*?)\1/g, "$2")}</span>
        ),
      )}
    </>
  );
}

function SourceCard({ s, active, onCite, idPrefix }: { s: Source; active: boolean; onCite: Props["onCite"]; idPrefix: string }) {
  const parts = s.heading_path.split(" > ");
  const section = parts[parts.length - 1];
  const trail = parts.slice(0, -1);
  return (
    <li
      id={`${idPrefix}source-${s.number}`}
      className={`source${active ? " is-active" : ""}`}
      onMouseEnter={() => onCite(s.number)}
      onMouseLeave={() => onCite(null)}
    >
      <span className="source-num" aria-hidden="true">
        {s.number}
      </span>
      <div className="source-text">
        {trail.length > 0 && (
          <p className="source-trail">
            <Heading text={trail.join(" › ")} />
          </p>
        )}
        <p className="source-section">
          <Heading text={section} />
        </p>
        <a className="source-link" href={s.url} target="_blank" rel="noreferrer">
          Open section in FastAPI docs
        </a>
      </div>
    </li>
  );
}

export default function SourceList({ sources, cited, done, activeCite, onCite, idPrefix = "" }: Props) {
  if (sources.length === 0) return null;

  // While the answer streams we don't know which sources it will cite yet.
  if (!done) {
    return (
      <div className="sources">
        <p className="sources-note">Reading {sources.length} sections…</p>
        <ol className="source-list is-pending">
          {sources.map((s) => (
            <SourceCard key={s.id} s={s} active={activeCite === s.number} onCite={onCite} idPrefix={idPrefix} />
          ))}
        </ol>
      </div>
    );
  }

  const citedSet = new Set(cited);
  const used = sources.filter((s) => citedSet.has(s.number));
  const unused = sources.filter((s) => !citedSet.has(s.number));

  return (
    <div className="sources">
      {used.length > 0 ? (
        <ol className="source-list">
          {used.map((s) => (
            <SourceCard key={s.id} s={s} active={activeCite === s.number} onCite={onCite} idPrefix={idPrefix} />
          ))}
        </ol>
      ) : (
        <p className="sources-note">This answer doesn't cite any section.</p>
      )}
      {unused.length > 0 && (
        <details className="sources-unused">
          <summary>
            {unused.length} more {unused.length === 1 ? "section was" : "sections were"} read but not cited
          </summary>
          <ol className="source-list is-muted">
            {unused.map((s) => (
              <SourceCard key={s.id} s={s} active={activeCite === s.number} onCite={onCite} idPrefix={idPrefix} />
            ))}
          </ol>
        </details>
      )}
    </div>
  );
}
