import { motion } from "framer-motion";
import { useState } from "react";
import { SYSTEM, duration, weekday } from "../../lib/format";
import type { Story } from "../../lib/types";
import styles from "./LastDay.module.css";

const DESIGNS = [
  { key: "status_quo", label: "Tickets, by hand" },
  { key: "scripts", label: "Script per system" },
  { key: "autopilot", label: "Autopilot" },
] as const;
const WINDOW_H = 7 * 24;
const TICKS = [0, 24, 48, 72, 96, 120, 144, 168];

export function LastDay({ stories }: { stories: Story[] }) {
  const [who, setWho] = useState(0);
  const [design, setDesign] = useState<(typeof DESIGNS)[number]["key"]>("status_quo");
  const s = stories[who]!;
  const removal = s.removal_hours[design];
  const systems = Object.keys(removal);
  const name = s.upn.split("@")[0]!.replace(/\d+$/, "").split(".").map((p) => p[0]!.toUpperCase() + p.slice(1)).join(" ");

  return (
    <div className={styles.wrap}>
      <div className={styles.controls}>
        <div role="tablist" aria-label="Leaver" className={styles.people}>
          {stories.map((x, i) => (
            <button key={x.upn} role="tab" type="button" aria-selected={i === who} className={styles.person} onClick={() => setWho(i)}>
              Company {i + 1}
            </button>
          ))}
        </div>
        <div role="radiogroup" aria-label="How the change is made" className={styles.designs}>
          {DESIGNS.map((d) => (
            <button
              key={d.key}
              type="button"
              role="radio"
              aria-checked={d.key === design}
              className={styles.design}
              data-design={d.key}
              onClick={() => setDesign(d.key)}
            >
              {d.label}
            </button>
          ))}
        </div>
      </div>
      <p className={styles.who}>
        {name}, {s.dept}, last day {weekday(s.last_day)} at 18:00. HR recorded the leave on time.
      </p>
      <svg className={styles.chart} viewBox={`0 0 760 ${44 + systems.length * 52}`} role="img" aria-label={`${DESIGNS.find((d) => d.key === design)!.label}: ${systems.map((k) => `${SYSTEM[k]} ${duration(removal[k] ?? null)}`).join(", ")}`}>
        {TICKS.map((h) => {
          const x = 170 + (h / WINDOW_H) * 560;
          return (
            <g key={h}>
              <line x1={x} x2={x} y1={20} y2={20 + systems.length * 52} className={styles.grid} />
              <text x={x} y={14} className={styles.tick} textAnchor="middle">
                {h === 0 ? "18:00" : `+${h / 24} d`}
              </text>
            </g>
          );
        })}
        {systems.map((k, i) => {
          const h = removal[k] ?? null;
          const open = h === null || h > WINDOW_H;
          const w = h === null ? 560 : Math.max(3, Math.min(h, WINDOW_H) / WINDOW_H * 560);
          const y = 30 + i * 52;
          return (
            <g key={k}>
              <text x={0} y={y + 20} className={styles.system}>
                {SYSTEM[k]}
              </text>
              <rect x={170} y={y + 4} width={560} height={24} className={styles.lane} rx={3} />
              <motion.rect
                x={170}
                y={y + 4}
                height={24}
                rx={3}
                className={h !== null && h < 1 ? styles.closed : styles.open}
                initial={false}
                animate={{ width: w }}
                transition={{ duration: 0.4, ease: [0.2, 0, 0, 1] }}
              />
              <text x={open ? 724 : Math.min(170 + w + 8, 640)} y={y + 21} className={styles.value} textAnchor={open ? "end" : "start"}>
                {h !== null && h < 1 ? "closed at 18:00" : h === null ? "still open at the end of the run" : `open for ${duration(h)}`}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
}
