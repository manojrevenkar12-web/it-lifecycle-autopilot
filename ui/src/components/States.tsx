import type { ReactNode } from "react";
import styles from "./States.module.css";

export function Skeleton({ lines = 3, tall = false }: { lines?: number; tall?: boolean }) {
  return (
    <div className={styles.skeleton} aria-busy="true" aria-label="Loading results">
      {Array.from({ length: lines }, (_, i) => (
        <span key={i} className={tall ? styles.tall : styles.line} style={{ width: `${92 - i * 11}%` }} />
      ))}
    </div>
  );
}

export function ErrorState({ message, onRetry }: { message: string; onRetry: () => void }) {
  return (
    <div className={styles.state} role="alert">
      <h3>The results didn't load</h3>
      <p>
        {message} Run <code>ila snapshot</code> to write them again, then retry.
      </p>
      <button type="button" className={styles.button} onClick={onRetry}>
        Try again
      </button>
    </div>
  );
}

export function EmptyState({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className={styles.state}>
      <h3>{title}</h3>
      <p>{children}</p>
    </div>
  );
}

export function Section({ id, title, lede, children }: { id: string; title: string; lede?: ReactNode; children: ReactNode }) {
  return (
    <section className={styles.section} aria-labelledby={`${id}-title`}>
      <h2 id={`${id}-title`}>{title}</h2>
      {lede ? <p className={styles.lede}>{lede}</p> : null}
      {children}
    </section>
  );
}
