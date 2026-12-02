import { motion } from "framer-motion";
import { eur } from "../../lib/format";
import type { Snapshot } from "../../lib/types";
import styles from "./Savings.module.css";

const ROWS = [
  { key: "status_quo", label: "Tickets and a service desk" },
  { key: "scripts", label: "Scripts and a service desk" },
  { key: "autopilot", label: "Autopilot and the Slack agent" },
] as const;

export function Savings({ yearly }: { yearly: Snapshot["yearly"] }) {
  const max = Math.max(...ROWS.map((r) => yearly[r.key].total_eur));
  return (
    <div className={styles.rows}>
      {ROWS.map((r, i) => {
        const y = yearly[r.key];
        return (
          <div key={r.key} className={styles.row} data-ours={r.key === "autopilot"}>
            <span className={styles.label}>{r.label}</span>
            <div className={styles.track} role="img" aria-label={`${r.label}: ${eur(y.total_eur)} a year`}>
              <motion.span
                className={styles.it}
                initial={{ scaleX: 0 }}
                animate={{ scaleX: 1 }}
                transition={{ duration: 0.5, delay: 0.1 + i * 0.06, ease: [0.2, 0, 0, 1] }}
                style={{ width: `${(y.it_eur / max) * 100}%` }}
              />
              <motion.span
                className={styles.lic}
                initial={{ scaleX: 0 }}
                animate={{ scaleX: 1 }}
                transition={{ duration: 0.5, delay: 0.16 + i * 0.06, ease: [0.2, 0, 0, 1] }}
                style={{ width: `${(y.licence_waste_eur / max) * 100}%` }}
              />
            </div>
            <span className={styles.total}>{eur(y.total_eur)}</span>
            <span className={styles.detail}>
              {y.it_hours_per_week.toFixed(1)} IT hours a week, {eur(y.licence_waste_eur)} of licences nobody uses
            </span>
          </div>
        );
      })}
      <p className={styles.key}>
        <span className={styles.swatchIt} /> IT time at €55/h <span className={styles.swatchLic} /> licence waste
      </p>
    </div>
  );
}
