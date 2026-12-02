import type { Audit } from "../../lib/types";
import { EmptyState } from "../../components/States";
import { weekday } from "../../lib/format";
import styles from "./AuditLog.module.css";

const ACTION: Record<string, string> = {
  reset_password: "Reset link sent",
  grant: "Added after confirm",
  install: "Installed after confirm",
  device_fix: "Fix run after confirm",
  ai_seat: "Seat given after confirm",
  approval: "Sent for approval",
  escalate: "Passed to the desk",
  deny: "Refused",
};

export function AuditLog({ rows }: { rows: Audit[] }) {
  if (!rows.length) return <EmptyState title="No decisions logged">The agent has not handled a request in this run.</EmptyState>;
  return (
    <ol className={styles.log}>
      {rows.map((r) => {
        const day = Math.floor(r.t / 86400);
        const hh = Math.floor((r.t % 86400) / 3600);
        const mm = Math.floor((r.t % 3600) / 60);
        return (
          <li key={r.request} className={styles.row} data-decision={r.decision}>
            <time className={styles.when}>
              {weekday(day)} {String(hh).padStart(2, "0")}:{String(mm).padStart(2, "0")}
            </time>
            <span className={styles.who}>{r.requester.split("@")[0]}</span>
            <span className={styles.what}>
              {r.intent}
              {r.entity ? `: ${r.entity}` : ""}
            </span>
            <strong className={styles.decision}>{ACTION[r.decision] ?? r.decision}</strong>
            <span className={styles.rule}>{r.rule}</span>
          </li>
        );
      })}
    </ol>
  );
}
