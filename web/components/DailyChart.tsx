"use client";

import { useState } from "react";
import type { DailyStats } from "@/lib/types";

// One series (questions per day): one validated hue, no legend, values in the tooltip
// and in the table view below the chart.
const BAR = "#00897B";
const W = 640;
const H = 200;
const PAD = { top: 12, right: 8, bottom: 28, left: 36 };

function niceMax(v: number) {
  if (v <= 5) return 5;
  const p = Math.pow(10, Math.floor(Math.log10(v)));
  return Math.ceil(v / p) * p;
}

function shortDay(iso: string) {
  const d = new Date(`${iso}T00:00:00Z`);
  return d.toLocaleDateString(undefined, { month: "short", day: "numeric", timeZone: "UTC" });
}

/** Column with a 4px rounded top and a square base. */
function columnPath(x: number, y: number, w: number, h: number) {
  const r = Math.min(4, w / 2, h);
  return `M${x},${y + h} V${y + r} Q${x},${y} ${x + r},${y} H${x + w - r} Q${x + w},${y} ${x + w},${y + r} V${y + h} Z`;
}

export default function DailyChart({ daily, fmtMs, fmtUsd }: {
  daily: DailyStats[];
  fmtMs: (v: number | null) => string;
  fmtUsd: (v: number | null) => string;
}) {
  const [hover, setHover] = useState<number | null>(null);
  if (daily.length === 0) return <p className="admin-empty">No questions in this period yet.</p>;

  const max = niceMax(Math.max(...daily.map((d) => d.queries)));
  const plotW = W - PAD.left - PAD.right;
  const plotH = H - PAD.top - PAD.bottom;
  const slot = plotW / daily.length;
  const barW = Math.max(2, Math.min(24, slot - 2));   // <= 24px, 2px gap between neighbours
  const y = (v: number) => PAD.top + plotH - (v / max) * plotH;
  const labelEvery = Math.ceil(daily.length / 7);
  const ticks = [0, max / 2, max];
  const h = hover === null ? null : daily[hover];

  return (
    <div className="chart">
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Questions per day">
        {ticks.map((t) => (
          <g key={t}>
            <line x1={PAD.left} x2={W - PAD.right} y1={y(t)} y2={y(t)} className="chart-grid" />
            <text x={PAD.left - 6} y={y(t) + 4} className="chart-axis" textAnchor="end">
              {Math.round(t)}
            </text>
          </g>
        ))}
        {daily.map((d, i) => {
          const cx = PAD.left + slot * i + slot / 2;
          const top = y(d.queries);
          return (
            <g key={d.day}>
              {d.queries > 0 && (
                <path d={columnPath(cx - barW / 2, top, barW, PAD.top + plotH - top)} fill={BAR}
                      opacity={hover === null || hover === i ? 1 : 0.45} />
              )}
              {i % labelEvery === 0 && (
                <text x={cx} y={H - 8} className="chart-axis" textAnchor="middle">{shortDay(d.day)}</text>
              )}
              {/* Hit target: the whole slot, taller and wider than the bar. */}
              <rect x={PAD.left + slot * i} y={PAD.top} width={slot} height={plotH} fill="transparent"
                    onMouseEnter={() => setHover(i)} onMouseLeave={() => setHover(null)}
                    onFocus={() => setHover(i)} onBlur={() => setHover(null)} tabIndex={0}
                    aria-label={`${shortDay(d.day)}: ${d.queries} questions`} />
            </g>
          );
        })}
      </svg>
      {h && hover !== null && (
        <div className="chart-tip" style={{ left: `${((PAD.left + slot * hover + slot / 2) / W) * 100}%` }}>
          <strong>{shortDay(h.day)}</strong>
          <span>{h.queries} questions</span>
          <span>p50 {fmtMs(h.p50_ms)}, p95 {fmtMs(h.p95_ms)}</span>
          <span>{fmtUsd(h.cost_usd)} total</span>
        </div>
      )}
      <details className="chart-table">
        <summary>Show as table</summary>
        <table>
          <thead>
            <tr><th>Day</th><th>Questions</th><th>p50</th><th>p95</th><th>Cost</th></tr>
          </thead>
          <tbody>
            {daily.map((d) => (
              <tr key={d.day}>
                <td>{shortDay(d.day)}</td><td>{d.queries}</td><td>{fmtMs(d.p50_ms)}</td>
                <td>{fmtMs(d.p95_ms)}</td><td>{fmtUsd(d.cost_usd)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </div>
  );
}
