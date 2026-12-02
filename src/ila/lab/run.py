"""Run one company for 26 weeks under each design and score it against the truth.

Designs
- status_quo: HR emails IT; a person does each change by hand in each admin console, when the
  ticket queue gets to it. People forget a system now and then, and movers often keep old access.
  A quarterly access review cleans up most of what is left.
- scripts: one script per system fires when HR records the change. Any API error stops that
  system's script; a person fixes it when someone notices. AI seats and temporary grants are
  manual. Same quarterly review.
- autopilot: changes are scheduled on their effective dates (contract end dates included), run
  through the converging runner with retries, and every night a reconcile compares every system
  with HR and fixes drift: expired temporary access, unused AI seats, accounts of people who left.
- ablations: autopilot without the nightly reconcile, without retries, and ignoring contract end dates.
"""

from __future__ import annotations

import copy
import heapq
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass
from itertools import pairwise
from typing import Any, cast

import numpy as np

from ila.core.rng import rng
from ila.core.settings import settings
from ila.engine.runner import Runner, StepStore, plan
from ila.tenants.fake import ApiError, Tenant, tenants
from ila.world.company import DAY, HOUR, SYSTEMS, Company, Employee, build, desired

DESIGNS = ["status_quo", "scripts", "autopilot", "no_reconcile", "no_retries", "no_contract_end_dates"]
SCRIPTED = ["entra", "google", "slack", "intune", "jamf"]  # the scripts never covered AI seat consoles
WEEK = 7 * DAY


def known_view(e: Employee, t: float, use_contract_end: bool = True) -> Employee:
    """The HR record as the engine can see it at time t."""
    v = copy.copy(e)
    end_known = e.end is not None and ((use_contract_end and e.contractor) or (e.leaver_known is not None and e.leaver_known <= t))
    v.end = e.end if end_known else None
    v.moves = [m for m, k in zip(e.moves, e.move_known, strict=True) if k <= t]
    return v


def fresh_tenants(co: Company) -> dict[str, Tenant]:
    s = settings()
    ts = tenants(co.seed, s.systems["systems"], dict(s.systems["licence_pools"]))
    for e in co.employees:
        if e.employed(0):
            for sys_, items in desired(e, 0).items():
                ts[sys_].seed_account(e.upn, items - {"account"})
    base = s.company["base_licences"]
    for eid, sys_, item in co.initial_drift:
        e = co.employees[eid]
        if item == "account":
            ts[sys_].seed_account(e.upn, {f"lic:{x}" for x in base.get(sys_, [])})
        elif e.upn in ts[sys_].accounts:
            ts[sys_].accounts[e.upn].items.add(item)
            ts[sys_].log.append((0.0, e.upn, item, True))
    return ts


def manual(ts: Tenant, upn: str, want: set[str] | None, t: float, remove_extras: bool = True) -> None:
    """A person makes the change in the admin console (no API limits)."""
    actual = ts.get(upn, t, api=False)
    for op, item in plan(actual, want, remove_extras):
        try:
            if op == "create":
                if upn not in ts.accounts:
                    ts.create(upn, t, api=False)
            elif op in ("enable", "disable"):
                ts.set_enabled(upn, op == "enable", t, api=False)
            elif op == "add":
                ts.add(upn, item, t, api=False)
            else:
                ts.remove(upn, item, t, api=False)
        except ApiError:
            continue  # e.g. no licence left: the admin moves on


@dataclass
class Sim:
    co: Company
    design: str
    ts: dict[str, Tenant]
    minutes: float = 0.0
    parked: int = 0
    runs: int = 0
    notes: list[dict[str, Any]] | None = None


def _workday_slot(t: float, used: dict[int, float], need: float, cap: float) -> float:
    d = int(t // DAY)
    if (t % DAY) > 17 * HOUR:
        d += 1
    while True:
        if d % 7 < 5 and (used[d] + need <= cap or used[d] == 0):
            start = d * DAY + 9 * HOUR + used[d] * 60
            used[d] += need
            return max(start, t)
        d += 1


def run_status_quo(co: Company, design: str) -> Sim:
    """status_quo and scripts. Events run in time order: a ticket reserves a slot in the IT queue,
    and the work happens at that slot; scripts run at once and a failed one waits to be noticed."""
    s = settings()
    e_cfg = s.engine
    sq = e_cfg["status_quo"]
    sc = e_cfg["scripts"]
    sim = Sim(co, design, fresh_tenants(co))
    g = rng(co.seed, "manual", design)
    cap = float(sq["lifecycle_hours_per_week"]) * 60 / 5
    used: dict[int, float] = defaultdict(float)
    H = co.horizon
    scripts = design == "scripts"
    runner = Runner(StepStore(), [float(x) for x in sc["backoff_seconds"]], int(sc["max_attempts"]))
    events: list[tuple[float, int, str, int, int, str]] = []
    seq = 0

    def push(t: float, kind: str, eid: int = -1, idx: int = 0, name: str = "") -> None:
        nonlocal seq
        seq += 1
        heapq.heappush(events, (t, seq, kind, eid, idx, name))

    for e in co.employees:
        if 0 <= e.start < H:
            push(max(e.joiner_known, 0), "joiner", e.id)
        if e.end is not None and 0 <= e.end < H and e.leaver_known is not None:
            push(max(e.leaver_known, e.end), "leaver", e.id)
        for i, (when, _) in enumerate(e.moves):
            if 0 <= when < H:
                push(max(e.move_known[i], when), "mover", e.id, i)
        if e.ai_requested is not None and e.ai_requested < H:
            push(e.ai_requested, "ai", e.id)
        for j, (a, _, _) in enumerate(e.temp_grants):
            if a < H:
                push(a, "grant", e.id, j)
    every = int(sq["access_review_weeks"])
    for w in range(every, H // WEEK + 1, every):
        push(w * WEEK - 3 * DAY + 10 * HOUR, "review")

    while events:
        t, _, kind, eid, idx, name = heapq.heappop(events)
        if t >= H:
            break
        if kind == "review":
            sim.minutes += 360
            by_upn = co.by_upn()
            for sys_name, ten in sim.ts.items():
                for upn in sorted(ten.accounts):
                    emp = by_upn.get(upn)
                    if emp is None:
                        continue
                    want = desired(emp, t).get(sys_name)
                    acct = ten.accounts[upn]
                    if want is None and acct.enabled and g.random() < sq["review_catch"]:
                        manual(ten, upn, None, t)
                    elif want is not None:
                        for item in sorted(acct.items - want):
                            if g.random() < sq["review_catch"]:
                                ten.remove(upn, item, t, api=False)
            continue
        e = co.employees[eid]
        if kind == "fix":
            sim.minutes += float(sc["fix_minutes"])
            manual(sim.ts[name], e.upn, desired(e, int(t)).get(name), t)
            continue
        if kind in ("ai", "grant"):
            push(_workday_slot(t, used, 10, cap), "do_" + kind, eid, idx)
            continue
        if kind == "do_ai":
            sim.minutes += 10
            want = desired(e, int(t)).get("ai")
            if want is not None:
                manual(sim.ts["ai"], e.upn, want, t, remove_extras=False)
            continue
        if kind == "do_grant":
            sim.minutes += 10
            a, b, gname = e.temp_grants[idx]
            if a <= t < b and e.upn in sim.ts["entra"].accounts:
                sim.ts["entra"].add(e.upn, f"group:{gname}", t, api=False)
            continue
        if scripts and kind in ("joiner", "mover", "leaver"):
            sim.runs += 1
            at = e.start if kind == "joiner" else (e.moves[idx][0] if kind == "mover" else t)
            want_all = {} if kind == "leaver" else desired(e, int(max(at, t)))
            for sys_name in SCRIPTED:
                ten = sim.ts[sys_name]
                want = want_all.get(sys_name)
                if want is None and ten.accounts.get(e.upn) is None:
                    continue
                out = runner.converge(ten, e.upn, want, t, f"{kind}-{e.id}-{idx}-{sys_name}-{t}", remove_extras=(kind == "mover"))
                if not out.done:
                    sim.parked += 1
                    detect = e.start + 3 * HOUR if kind == "joiner" else t + float(sc["detect_days"][kind]) * DAY
                    push(max(detect, out.t), "fix", e.id, 0, sys_name)
            continue
        if kind in ("joiner", "mover", "leaver"):
            push(_workday_slot(t, used, float(sq["minutes"][kind]), cap), "do_" + kind, eid, idx)
            continue
        sim.minutes += float(sq["minutes"][kind[3:]])
        if kind == "do_joiner":
            for sys_name, want in desired(e, int(max(t, e.start))).items():
                if g.random() < sq["skip_step"]["joiner"]:
                    push(max(e.start + 3 * HOUR, t), "fix", e.id, 0, sys_name)
                    continue
                manual(sim.ts[sys_name], e.upn, want, t)
        elif kind == "do_mover":
            want_all = desired(e, int(t))
            forget = g.random() < sq["mover_forgets_old_access"]
            for sys_name, ten in sim.ts.items():
                if g.random() < sq["skip_step"]["mover"]:
                    continue
                want = want_all.get(sys_name)
                if want is None and e.upn in ten.accounts and sys_name in ("intune", "jamf"):
                    manual(ten, e.upn, None, t)
                elif want is not None:
                    manual(ten, e.upn, want, t, remove_extras=not forget)
        elif kind == "do_leaver":
            for ten in sim.ts.values():
                if e.upn in ten.accounts and g.random() >= sq["skip_step"]["leaver"]:
                    manual(ten, e.upn, None, t)
    if scripts:
        sim.minutes += float(e_cfg["maintenance_hours_per_week"]) * 60 * (H / WEEK)
    return sim


def run_autopilot(co: Company, design: str) -> Sim:
    s = settings()
    ap = s.engine["autopilot"]
    sim = Sim(co, design, fresh_tenants(co))
    H = co.horizon
    use_end = design != "no_contract_end_dates"
    attempts = 1 if design == "no_retries" else int(ap["max_attempts"])
    runner = Runner(StepStore(), [float(x) for x in ap["backoff_seconds"]], attempts)
    jobs: list[tuple[float, int, str, int, int]] = []
    seq = 0

    def push(t: float, kind: str, eid: int, idx: int = 0) -> None:
        nonlocal seq
        seq += 1
        heapq.heappush(jobs, (t, seq, kind, eid, idx))

    for e in co.employees:
        if 0 <= e.start < H:
            push(max(e.joiner_known, e.start - float(ap["joiner_lead_days"]) * DAY, 0), "joiner", e.id)
        if e.end is not None and 0 <= e.end < H:
            known = e.end if (use_end and e.contractor) else e.leaver_known
            if known is not None:
                push(max(known, e.end - 18 * HOUR + float(ap["leaver_hour"]) * HOUR), "leaver", e.id)
        for i, (when, _) in enumerate(e.moves):
            if 0 <= when < H:
                push(max(e.move_known[i], when), "mover", e.id, i)
        if e.ai_requested is not None and e.ai_requested < H:
            push(e.ai_requested, "ai", e.id)
        for j, (a, _, _) in enumerate(e.temp_grants):
            if a < H:
                push(a, "grant", e.id, j)
    if design != "no_reconcile":
        for d in range(1, H // DAY):
            push(d * DAY + float(ap["reconcile_hour"]) * HOUR, "reconcile", -1)

    def converge(name: str, upn: str, want: set[str] | None, t: float, wf: str) -> float:
        sim.runs += 1
        out = runner.converge(sim.ts[name], upn, want, t, wf)
        if not out.done:
            sim.parked += 1
            fix_t = (int(out.t // DAY) + 1) * DAY + 10 * HOUR
            while (fix_t // DAY) % 7 >= 5:
                fix_t += DAY
            sim.minutes += float(ap["park_fix_minutes"])
            push(fix_t, "fix", co.by_upn()[upn].id, SYSTEMS.index(name))
        return out.t

    by_upn = co.by_upn()
    while jobs:
        t, _, kind, eid, idx = heapq.heappop(jobs)
        if t >= H:
            break
        if kind == "reconcile":
            # One bulk export per system (with retries), then fix only what differs from HR.
            lead = float(ap["joiner_lead_days"]) * DAY
            wants = {
                e.upn: desired(known_view(e, t, use_end), max(t, e.start))
                for e in co.employees
                if e.start - lead <= t and e.joiner_known <= t
            }
            for name, ten in sim.ts.items():
                tt = t
                try:
                    tt, listed = runner._call(lambda x, ten=ten: ten.list_upns(x), tt)
                except ApiError:
                    sim.parked += 1  # the export failed; tomorrow's run tries again
                    continue
                seen = set(cast(list[str], listed)) | {u for u, w in wants.items() if name in w}
                for upn in sorted(seen):
                    if upn not in by_upn or (upn not in wants and upn not in ten.accounts):
                        continue
                    want = wants.get(upn, {}).get(name)
                    acct = ten.accounts.get(upn)
                    if want is None and (acct is None or not acct.enabled):
                        continue
                    if acct is not None and want is not None and acct.enabled and acct.items == want - {"account"}:
                        continue
                    tt = converge(name, upn, want, tt, f"recon-{int(t // DAY)}-{name}-{upn}")
            continue
        e = co.employees[eid]
        if kind == "fix":
            name = SYSTEMS[idx]
            manual(sim.ts[name], e.upn, desired(known_view(e, t, use_end), t).get(name), t)
            continue
        if kind == "joiner":
            want_all = desired(known_view(e, t, use_end), e.start)
            for name in SYSTEMS:
                if name in want_all:
                    converge(name, e.upn, want_all[name], t, f"join-{e.id}-{name}")
        elif kind == "leaver":
            for name, ten in sim.ts.items():
                if e.upn in ten.accounts:
                    converge(name, e.upn, None, t, f"leave-{e.id}-{name}")
        else:
            at = e.moves[idx][0] if kind == "mover" else t
            want_all = desired(known_view(e, max(t, at), use_end), max(t, at) + 1)
            names = SYSTEMS if kind == "mover" else (["ai"] if kind == "ai" else ["entra"])
            for name in names:
                want = want_all.get(name)
                if want is None and e.upn not in sim.ts[name].accounts:
                    continue
                converge(name, e.upn, want, t, f"{kind}-{e.id}-{idx}-{name}")
    sim.minutes += float(settings().engine["maintenance_hours_per_week"]) * 60 * (H / WEEK)
    return sim


# ---------------------------------------------------------------- scoring


def _intervals(events: list[tuple[float, bool]], horizon: float) -> list[tuple[float, float]]:
    out, on = [], None
    for t, present in sorted(events, key=lambda x: x[0]):
        if present and on is None:
            on = t
        elif not present and on is not None:
            out.append((on, t))
            on = None
    if on is not None:
        out.append((on, horizon))
    return out


def _overlap(a: list[tuple[float, float]], b: list[tuple[float, float]]) -> float:
    i = j = 0
    tot = 0.0
    while i < len(a) and j < len(b):
        lo, hi = max(a[i][0], b[j][0]), min(a[i][1], b[j][1])
        if hi > lo:
            tot += hi - lo
        if a[i][1] < b[j][1]:
            i += 1
        else:
            j += 1
    return tot


def _length(a: list[tuple[float, float]]) -> float:
    return sum(h - lo for lo, h in a)


def _desired_intervals(e: Employee, system: str, item: str, horizon: float) -> list[tuple[float, float]]:
    reclaim = int(settings().engine["autopilot"]["reclaim_unused_days"]) * DAY
    pts = {0.0, float(horizon), float(e.start)}
    if e.end is not None:
        pts.add(float(e.end))
    pts |= {float(m) for m, _ in e.moves}
    if e.ai_requested is not None:
        pts |= {float(e.ai_requested), float(e.ai_requested + reclaim)}
    for a, b, _ in e.temp_grants:
        pts |= {float(a), float(b)}
    xs = sorted(p for p in pts if 0 <= p <= horizon)
    out: list[tuple[float, float]] = []
    for lo, hi in pairwise(xs):
        if item in desired(e, int(lo)).get(system, set()):
            if out and out[-1][1] == lo:
                out[-1] = (out[-1][0], hi)
            else:
                out.append((lo, hi))
    return out


def score(sim: Sim) -> dict[str, Any]:
    s = settings()
    co, H = sim.co, float(sim.co.horizon)
    prices = s.company["licence_eur_per_month"]
    privileged = {f"group:{g}" for g in s.company["privileged_groups"]}
    by_upn = co.by_upn()
    hist: dict[tuple[str, str], dict[str, list[tuple[float, bool]]]] = defaultdict(lambda: defaultdict(list))
    for name, ten in sim.ts.items():
        for t, upn, item, present in ten.log:
            hist[(name, upn)][item].append((t, present))

    def state_at(name: str, upn: str, t: float) -> tuple[bool, set[str]]:
        h = hist.get((name, upn), {})
        enabled = False
        items = set()
        for item, evs in h.items():
            evs_sorted = sorted(evs, key=lambda x: x[0])
            k = bisect_right([x[0] for x in evs_sorted], t)
            if k and evs_sorted[k - 1][1]:
                if item == "account":
                    enabled = True
                else:
                    items.add(item)
        return enabled, items

    joiners = [e for e in co.employees if 0 <= e.start < H]
    ready = 0
    not_ready_late_hr = 0  # not ready, and HR told IT less than a working day before the start
    for e in joiners:
        ok = True
        for name, want in desired(e, e.start).items():
            enabled, items = state_at(name, e.upn, e.start)
            if not enabled or not (want - {"account"}) <= items:
                ok = False
                break
        ready += ok
        if not ok and e.joiner_known > e.start - DAY:
            not_ready_late_hr += 1

    leavers = [e for e in co.employees if e.end is not None and e.end < H]
    after_hours, slow, removal = 0.0, 0, []
    late_hours = 0.0
    after_late = 0.0  # access after leaving for people HR recorded late or never
    n_weeks = int(H // WEEK)
    weekly_open = [0] * n_weeks  # accounts of people who had left, still enabled at the end of each week
    for e in leavers:
        end = max(float(e.end), 0.0)  # type: ignore[arg-type]
        worst = 0.0
        late = e.leaver_known is None or e.leaver_known > e.end  # type: ignore[operator]
        for name in SYSTEMS:
            acc = _intervals(hist.get((name, e.upn), {}).get("account", []), H)
            after = _overlap(acc, [(end, H)])
            after_hours += after / HOUR
            if late:
                after_late += after / HOUR
            for w in range(n_weeks):
                tw = (w + 1) * WEEK - 1
                if tw >= end and any(lo <= tw < hi for lo, hi in acc):
                    weekly_open[w] += 1
            if after > 0:
                last_on = max(hi for lo, hi in acc if hi > end)
                worst = max(worst, last_on - end)
        if e.end is not None and e.end >= 0:
            removal.append(worst / HOUR)
            if e.leaver_known is not None and e.leaver_known > e.end:
                late_hours += (e.leaver_known - e.end) / HOUR
        if worst > DAY:
            slow += 1
    orphans = orphans_known = 0  # known: HR had recorded the leave (or the contract end date) before the end
    for ten in sim.ts.values():
        for upn, acct in ten.accounts.items():
            emp = by_upn.get(upn)
            if emp is not None and acct.enabled and not emp.employed(int(H) - 1):
                orphans += 1
                recorded = emp.leaver_known is not None and emp.leaver_known < H - DAY
                orphans_known += recorded or (emp.contractor and emp.end is not None)

    excess_priv = 0.0
    waste_eur = 0.0
    for (name, upn), by_item in hist.items():
        emp = by_upn.get(upn)
        if emp is None:
            continue
        acc = _intervals(by_item.get("account", []), H)
        for item, evs in by_item.items():
            if item == "account":
                continue
            have = _intervals(evs, H)
            if not have:
                continue
            want_iv = _desired_intervals(emp, name, item, H)
            extra = _length(have) - _overlap(have, want_iv)
            if item in privileged:
                excess_priv += (_overlap(have, acc) - _overlap(_clip(have, acc), want_iv)) / DAY
            if item.startswith("lic:"):
                waste_eur += extra / (30 * DAY) * float(prices.get(item[4:], 0))
    weeks = H / WEEK
    return {
        "joiners": len(joiners),
        "day1_ready": ready / max(len(joiners), 1),
        "leavers": sum(1 for e in leavers if e.end is not None and e.end >= 0),
        "access_hours_after_leave": after_hours,
        "after_leave_share_late_hr": after_late / after_hours if after_hours else 0.0,
        "weekly_open_after_leave": weekly_open,
        "median_hours_to_remove": float(np.median(removal)) if removal else 0.0,
        "p90_hours_to_remove": float(np.quantile(removal, 0.9)) if removal else 0.0,
        "leavers_over_24h": slow,
        "orphans_at_end": orphans,
        "orphans_known_to_hr": orphans_known,
        "not_ready_late_hr": not_ready_late_hr,
        "not_ready": len(joiners) - ready,
        "excess_privileged_days": excess_priv,
        "licence_waste_eur": waste_eur,
        "it_hours_per_week": sim.minutes / 60 / weeks,
        "parked": sim.parked,
        "runs": sim.runs,
        "api_calls": sum(t.calls for t in sim.ts.values()),
        "late_hr_hours": late_hours,
    }


def _clip(a: list[tuple[float, float]], b: list[tuple[float, float]]) -> list[tuple[float, float]]:
    out = []
    i = j = 0
    while i < len(a) and j < len(b):
        lo, hi = max(a[i][0], b[j][0]), min(a[i][1], b[j][1])
        if hi > lo:
            out.append((lo, hi))
        if a[i][1] < b[j][1]:
            i += 1
        else:
            j += 1
    return out


def run_company(seed: int) -> dict[str, Any]:
    from ila.world.company import summary

    co = build(seed)
    results = {}
    sims = {}
    for d in DESIGNS:
        sim = run_status_quo(co, d) if d in ("status_quo", "scripts") else run_autopilot(co, d)
        results[d] = score(sim)
        sims[d] = sim
    return {"seed": seed, "company": summary(co), "designs": results, "story": _story(co, sims)}


def _story(co: Company, sims: dict[str, Sim]) -> dict[str, Any]:
    """One leaver's last day, system by system: the leaver with the longest leftover access under the
    status quo among those HR recorded on time. Chosen by rule."""
    H = co.horizon
    cands = [
        e
        for e in co.employees
        if e.end is not None and 0 <= e.end < H - 14 * DAY and e.leaver_known is not None and e.leaver_known <= e.end
    ]
    if not cands:
        return {}

    def removal(sim: Sim, e: Employee) -> dict[str, float | None]:
        """Hours from the end of the last day until each account still open then was disabled."""
        out: dict[str, float | None] = {}
        end = float(e.end)  # type: ignore[arg-type]
        for name, ten in sim.ts.items():
            evs = sorted((t, p) for t, u, item, p in ten.log if u == e.upn and item == "account")
            before = [p for t, p in evs if t < end]
            if not before or not before[-1]:
                continue
            offs = [t for t, p in evs if not p and t >= end]
            out[name] = (offs[0] - end) / HOUR if offs and offs[0] < H else None
        return out

    def worst(e: Employee) -> float:
        r = removal(sims["status_quo"], e)
        return max((v if v is not None else 9999) for v in r.values()) if r else 0

    e = max(cands, key=worst)
    return {
        "upn": e.upn,
        "dept": e.dept_at(e.end - 1),  # type: ignore[operator]
        "contractor": e.contractor,
        "last_day": int(e.end // DAY),  # type: ignore[operator]
        "removal_hours": {d: removal(sims[d], e) for d in ("status_quo", "scripts", "autopilot")},
    }
