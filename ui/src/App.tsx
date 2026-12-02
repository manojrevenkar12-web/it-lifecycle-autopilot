import { ErrorState, Section, Skeleton } from "./components/States";
import { AgentTable } from "./features/agent/AgentTable";
import { AuditLog } from "./features/audit/AuditLog";
import { LifecycleTable } from "./features/lifecycle/LifecycleTable";
import { Savings } from "./features/savings/Savings";
import { LastDay } from "./features/story/LastDay";
import { Weekly } from "./features/weekly/Weekly";
import { int, pct } from "./lib/format";
import { useSnapshot } from "./lib/useSnapshot";
import styles from "./App.module.css";

export function App() {
  const s = useSnapshot();
  return (
    <main className={styles.page}>
      <header className={styles.head}>
        <p className={styles.kicker}>IT lifecycle autopilot</p>
        <h1>A leaver's last day, system by system</h1>
        <p className={styles.lede}>
          The red bar is how long each account stays open after 18:00 on someone's last day. Pick how IT makes the change.
        </p>
      </header>
      {s.state === "loading" ? <Skeleton lines={4} tall /> : null}
      {s.state === "error" ? <ErrorState message={s.message} onRetry={s.retry} /> : null}
      {s.state === "ready" ? <Body data={s.data} /> : null}
    </main>
  );
}

function Body({ data }: { data: import("./lib/types").Snapshot }) {
  const ap = data.lifecycle.find((x) => x.design === "autopilot")!;
  const agent = data.agent.find((x) => x.design === "autopilot")!;
  return (
    <>
      <LastDay stories={data.stories} />
      <Section
        id="money"
        title="What one company spends a year"
        lede={`${data.companies} simulated companies of ${data.company.employees_at_start} people, 26 weeks each, held-out seeds run once.`}
      >
        <Savings yearly={data.yearly} />
      </Section>
      <Section
        id="weekly"
        title="Accounts left open after people leave"
        lede={`What remains under the autopilot is HR's timing: ${pct(ap.after_leave_share_late_hr)} of it belongs to people HR recorded late or never.`}
      >
        <Weekly lifecycle={data.lifecycle} />
      </Section>
      <Section id="lifecycle" title="Joiners, movers and leavers" lede={`${int(ap.joiners)} joiners and ${int(ap.leavers)} leavers across the runs.`}>
        <LifecycleTable rows={data.lifecycle} />
      </Section>
      <Section
        id="agent"
        title="Requests in the IT Slack channel"
        lede={`${int(agent.requests)} requests, 30% in German. The model reads them; code decides; the person confirms before anything runs.`}
      >
        <AgentTable rows={data.agent} />
      </Section>
      <Section id="audit" title="The agent's first decisions in the audit log" lede="Every decision is written with the rule that made it.">
        <AuditLog rows={data.audit_sample} />
      </Section>
      <footer className={styles.foot}>
        Simulated companies, API failures and model errors; values in <code>config/</code>, config <code>{data.config_hash}</code>. The connectors
        are tested against mocked APIs, not a live tenant.
      </footer>
    </>
  );
}
