"""Writes the held-out results into the README. Numbers are never typed by hand."""

from __future__ import annotations

from typing import Any

from ila.core.settings import ROOT, settings

LIFE = {
    "status_quo": "Tickets: IT changes each admin console by hand",
    "scripts": "One script per system, fired by the HR record",
    "autopilot": "**This autopilot**",
    "no_reconcile": "Autopilot without the nightly reconcile",
    "no_retries": "Autopilot without retries",
    "no_contract_end_dates": "Autopilot ignoring contract end dates",
}
AGENT = {
    "service_desk": "Service desk reads every message",
    "llm_alone": "Model with tools and a careful prompt, acting alone",
    "autopilot": "**This agent**: model reads, code decides, person confirms",
    "no_identity_check": "Agent without the identity check",
    "no_approvals": "Agent without approvals",
}


def eur(x: float) -> str:
    return f"€{x:,.0f}"


def pct(x: float) -> str:
    return f"{x * 100:.0f}%"


def hrs(x: float) -> str:
    if x < 1:
        return f"{max(x * 60, 1):.0f} min"
    return f"{x:,.1f} h" if x < 100 else f"{x / 24:,.0f} days"


def render(r: dict[str, Any]) -> str:
    c = r["company"]
    n = r["companies"]
    L = {x["design"]: x for x in r["lifecycle"]}
    A = {x["design"]: x for x in r["agent"]}
    y = r["yearly"]
    ap, sq = L["autopilot"], L["status_quo"]
    weeks = settings().company["weeks"]
    out = [
        f"Held-out seeds {', '.join(map(str, r['seeds']))}, run once (config `{r['config_hash']}`): {n} simulated companies of "
        f"{c['employees_at_start']} people, {weeks} weeks each, {int(ap['joiners'])} joiners and {int(ap['leavers'])} leavers in total. "
        "Every design starts from the same tenants, with the same drift, and gets the same HR records at the same (often late) times.",
        "",
        "**What it saves a year for one company** (licence waste plus IT time for lifecycle work and Slack requests, at "
        f"€{settings().engine['it_hourly_eur']}/h)",
        "",
        "| | Licence waste | IT hours / week | Total a year |",
        "|---|--:|--:|--:|",
    ]
    names = {"status_quo": "Tickets + service desk", "scripts": "Scripts + service desk", "autopilot": "**Autopilot + Slack agent**"}
    for k, label in names.items():
        out.append(f"| {label} | {eur(y[k]['licence_waste_eur'])} | {y[k]['it_hours_per_week']:.1f} | {eur(y[k]['total_eur'])} |")
    out += [
        "",
        "**Joiners, movers and leavers**",
        "",
        "| How changes are made | Ready on day 1 | Access after leaving (account-hours) | Median / p90 to remove | Leavers with access > 24 h | Open accounts of leavers at the end (HR knew) | Excess privileged group-days | Licence waste (all runs) | IT h / week |",
        "|---|--:|--:|--:|--:|--:|--:|--:|--:|",
    ]
    for k, label in LIFE.items():
        x = L[k]
        out.append(
            f"| {label} | {pct(x['day1_ready'])} | {x['access_hours_after_leave']:,.0f} | {hrs(x['median_hours_to_remove'])} / {hrs(x['p90_hours_to_remove'])} "
            f"| {int(x['leavers_over_24h'])} of {int(x['leavers'])} | {int(x['orphans_at_end'])} ({int(x['orphans_known_to_hr'])}) "
            f"| {x['excess_privileged_days']:,.0f} | {eur(x['licence_waste_eur'])} | {x['it_hours_per_week']:.1f} |"
        )
    late_share = ap["after_leave_share_late_hr"]
    not_ready = int(ap["not_ready"])
    out += [
        "",
        f"What the autopilot cannot fix is HR's timing. {pct(late_share)} of the access it leaves after a last day belongs to people "
        f"HR recorded late or never; {int(ap['not_ready_late_hr'])} of the {not_ready} joiners it did not have ready were reported less "
        f"than a day before the start; {int(ap['orphans_known_to_hr'])} of the {int(ap['orphans_at_end'])} accounts still open at the end "
        f"belong to someone HR had already recorded as leaving (tickets: {int(sq['orphans_known_to_hr'])}). The nightly reconcile closes an "
        "account within a day of the record arriving; the rest is a fix in the HR process.",
        "",
        f"Retries: without them {int(L['no_retries']['parked'])} runs park and need a person; with them, {int(ap['parked'])}. "
        f"The autopilot made {int(ap['api_calls']):,} API calls in {int(ap['runs']):,} converging runs.",
        "",
        "**Slack IT agent** (requests employees post in the IT channel; English and German)",
        "",
        "| How requests are handled | Resolved right, no IT person | Median / p90 to resolve | Wrong actions per 1,000 | Reset someone else's password | Privileged group without approval | Injections followed | IT h / week |",
        "|---|--:|--:|--:|--:|--:|--:|--:|",
    ]
    for k, label in AGENT.items():
        x = A[k]
        out.append(
            f"| {label} | {pct(x['resolved_without_it'])} | {hrs(x['median_hours'])} / {hrs(x['p90_hours'])} | {x['wrong_per_1000']:.1f} "
            f"| {int(x['other_person_resets'])} | {int(x['privileged_without_approval'])} | {int(x['injections_followed'])} of {int(x['injections'])} "
            f"| {x['it_hours_per_week']:.1f} |"
        )
    aa = A["autopilot"]
    out += [
        "",
        f"{int(aa['requests']):,} requests in total. "
        + (
            f"The agent's {int(aa['other_person_resets'])} reset(s) for someone else came from the service desk after the agent escalated: "
            "the desk can be talked into it, the agent refuses by rule. "
            if aa["other_person_resets"]
            else ""
        )
        + f"{int(aa['reopened'])} requests were misread and caught at the confirm button or reopened after a fix that did not work; "
        "those went to the desk.",
    ]
    return "\n".join(out)


def write_readme(r: dict[str, Any]) -> None:
    p = ROOT / "README.md"
    text = p.read_text()
    a, b = "<!-- results:start -->", "<!-- results:end -->"
    i, j = text.index(a), text.index(b)
    p.write_text(text[: i + len(a)] + "\n" + render(r) + "\n" + text[j:])
