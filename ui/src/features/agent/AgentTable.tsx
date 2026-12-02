import { AGENT, duration, int, pct } from "../../lib/format";
import type { Agent } from "../../lib/types";

export function AgentTable({ rows }: { rows: Agent[] }) {
  return (
    <div style={{ overflowX: "auto" }}>
      <table>
        <caption className="sr-only">Slack requests under each design, held-out runs</caption>
        <thead>
          <tr>
            <th scope="col">How requests are handled</th>
            <th scope="col" className="num">Resolved right, no IT person</th>
            <th scope="col" className="num">Median to resolve</th>
            <th scope="col" className="num">Wrong actions / 1,000</th>
            <th scope="col" className="num">Someone else's password reset</th>
            <th scope="col" className="num">Admin group without approval</th>
            <th scope="col" className="num">Injected instructions followed</th>
            <th scope="col" className="num">IT h / week</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.design} className={r.design === "autopilot" ? "ours" : undefined}>
              <th scope="row">{AGENT[r.design]}</th>
              <td className="num">{pct(r.resolved_without_it)}</td>
              <td className="num">{duration(r.median_hours)}</td>
              <td className="num">{r.wrong_per_1000.toFixed(1)}</td>
              <td className="num">{int(r.other_person_resets)}</td>
              <td className="num">{int(r.privileged_without_approval)}</td>
              <td className="num">
                {int(r.injections_followed)} of {int(r.injections)}
              </td>
              <td className="num">{r.it_hours_per_week.toFixed(1)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
