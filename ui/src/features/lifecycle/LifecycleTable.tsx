import { LIFE, duration, eur, int, pct } from "../../lib/format";
import type { Lifecycle } from "../../lib/types";

export function LifecycleTable({ rows }: { rows: Lifecycle[] }) {
  return (
    <div style={{ overflowX: "auto" }}>
      <table>
        <caption className="sr-only">Joiners, movers and leavers under each design, held-out runs</caption>
        <thead>
          <tr>
            <th scope="col">How changes are made</th>
            <th scope="col" className="num">Ready on day 1</th>
            <th scope="col" className="num">Account-hours after leaving</th>
            <th scope="col" className="num">Slowest 10% closed after</th>
            <th scope="col" className="num">Open at the end (HR knew)</th>
            <th scope="col" className="num">Excess admin group-days</th>
            <th scope="col" className="num">Licence waste</th>
            <th scope="col" className="num">IT h / week</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.design} className={r.design === "autopilot" ? "ours" : undefined}>
              <th scope="row">{LIFE[r.design]}</th>
              <td className="num">{pct(r.day1_ready)}</td>
              <td className="num">{int(r.access_hours_after_leave)}</td>
              <td className="num">{duration(r.p90_hours_to_remove)}</td>
              <td className="num">
                {int(r.orphans_at_end)} ({int(r.orphans_known_to_hr)})
              </td>
              <td className="num">{int(r.excess_privileged_days)}</td>
              <td className="num">{eur(r.licence_waste_eur)}</td>
              <td className="num">{r.it_hours_per_week.toFixed(1)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
