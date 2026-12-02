import { useState } from "react";
import { LIFE } from "../../lib/format";
import type { Lifecycle } from "../../lib/types";
import styles from "./Weekly.module.css";

const SERIES = [
  { key: "status_quo", color: "var(--tickets)" },
  { key: "scripts", color: "var(--script)" },
  { key: "autopilot", color: "var(--auto)" },
];
const W = 760;
const H = 300;
const L = 44;
const R = 150;
const T = 16;
const B = 34;

export function Weekly({ lifecycle }: { lifecycle: Lifecycle[] }) {
  const by = Object.fromEntries(lifecycle.map((x) => [x.design, x]));
  const rows = SERIES.map((s) => ({ ...s, values: by[s.key]!.weekly_open_after_leave }));
  const n = rows[0]!.values.length;
  const max = Math.ceil(Math.max(...rows.flatMap((r) => r.values)) / 10) * 10;
  const x = (i: number) => L + (i / (n - 1)) * (W - L - R);
  const y = (v: number) => T + (1 - v / max) * (H - T - B);
  const [hover, setHover] = useState<number | null>(null);
  const label = rows.map((r) => `${LIFE[r.key]}: ${Math.round(r.values[n - 1]!)} at week ${n}`).join("; ");

  return (
    <figure className={styles.fig}>
      <svg
        viewBox={`0 0 ${W} ${H}`}
        className={styles.chart}
        role="img"
        aria-label={`Accounts of people who had left, still enabled at the end of each week. ${label}`}
        onMouseLeave={() => setHover(null)}
        onMouseMove={(e) => {
          const box = (e.currentTarget as SVGSVGElement).getBoundingClientRect();
          const px = ((e.clientX - box.left) / box.width) * W;
          const i = Math.round(((px - L) / (W - L - R)) * (n - 1));
          setHover(i >= 0 && i < n ? i : null);
        }}
      >
        {[0, 0.25, 0.5, 0.75, 1].map((f) => (
          <g key={f}>
            <line x1={L} x2={W - R} y1={y(f * max)} y2={y(f * max)} className={styles.grid} />
            <text x={L - 8} y={y(f * max) + 4} textAnchor="end" className={styles.tick}>
              {Math.round(f * max)}
            </text>
          </g>
        ))}
        {[1, 5, 9, 13, 17, 21, 26].map((w) => (
          <text key={w} x={x(w - 1)} y={H - 10} textAnchor="middle" className={styles.tick}>
            week {w}
          </text>
        ))}
        {rows.map((r) => (
          <g key={r.key}>
            <polyline
              fill="none"
              stroke={r.color}
              strokeWidth={2}
              strokeLinejoin="round"
              points={r.values.map((v, i) => `${x(i)},${y(v)}`).join(" ")}
            />
            <text x={W - R + 8} y={y(r.values[n - 1]!) + 4} className={styles.end}>
              {LIFE[r.key]} {Math.round(r.values[n - 1]!)}
            </text>
          </g>
        ))}
        {hover !== null ? (
          <g>
            <line x1={x(hover)} x2={x(hover)} y1={T} y2={H - B} className={styles.cross} />
            {rows.map((r) => (
              <circle key={r.key} cx={x(hover)} cy={y(r.values[hover]!)} r={4} fill={r.color} stroke="var(--surface)" strokeWidth={2} />
            ))}
          </g>
        ) : null}
      </svg>
      {hover !== null ? (
        <div className={styles.tip} role="status">
          <strong>Week {hover + 1}</strong>
          {rows.map((r) => (
            <span key={r.key}>
              <i style={{ background: r.color }} /> {LIFE[r.key]}: {Math.round(r.values[hover]!)}
            </span>
          ))}
        </div>
      ) : null}
      <figcaption className={styles.cap}>
        Average per company. The scripts' line drops each quarter when the access review catches what they left behind.
      </figcaption>
    </figure>
  );
}
