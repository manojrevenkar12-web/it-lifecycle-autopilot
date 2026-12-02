"""A company with its own ground truth: who works here, when, in which team, and what they should have.

Time is in seconds from the Monday the simulation starts. HR records changes late, or, for some
contractors, never: those contracts simply end on the date in the contract record.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np

from ila.core.rng import rng
from ila.core.settings import settings

DAY = 86_400
HOUR = 3_600
FIRST = [
    "anna",
    "ben",
    "chiara",
    "deniz",
    "elif",
    "felix",
    "greta",
    "hamid",
    "ines",
    "jonas",
    "kemal",
    "lea",
    "malte",
    "nora",
    "oskar",
    "paula",
    "quentin",
    "rosa",
    "samir",
    "tara",
    "ulrike",
    "viktor",
    "wiebke",
    "yusuf",
    "zoe",
]
LAST = [
    "adler",
    "becker",
    "celik",
    "dietrich",
    "engel",
    "fischer",
    "graf",
    "hoffmann",
    "iqbal",
    "jung",
    "keller",
    "lorenz",
    "meyer",
    "neumann",
    "ozturk",
    "peters",
    "quast",
    "richter",
    "schulz",
    "thiel",
    "ulrich",
    "vogel",
    "wagner",
    "yilmaz",
    "ziegler",
]
SYSTEMS = ["entra", "google", "slack", "intune", "jamf", "ai"]


@dataclass
class Employee:
    id: int
    upn: str
    dept: str
    contractor: bool
    start: int  # seconds; first working day 09:00
    end: int | None = None  # access should end at 18:00 on the last day
    moves: list[tuple[int, str]] = field(default_factory=list)  # (effective time, new department)
    joiner_known: int = 0  # when HR told IT about the start
    leaver_known: int | None = None  # when HR recorded the leave; None = never (silent contract end)
    move_known: list[int] = field(default_factory=list)
    ai_requested: int | None = None  # when they asked for an AI seat
    ai_uses: bool = False
    temp_grants: list[tuple[int, int, str]] = field(default_factory=list)  # (from, until, privileged group)

    def dept_at(self, t: float) -> str:
        d = self.dept
        for when, new in self.moves:
            if t >= when:
                d = new
        return d

    def employed(self, t: float) -> bool:
        return self.start <= t and (self.end is None or t < self.end)


@dataclass
class Company:
    seed: int
    horizon: int
    employees: list[Employee]
    initial_drift: list[tuple[int, str, str]]  # (employee id, system, item) present at t0 but not entitled

    def by_upn(self) -> dict[str, Employee]:
        return {e.upn: e for e in self.employees}


def desired(e: Employee, t: float) -> dict[str, set[str]]:
    """What each system should hold for this person at time t. A system missing from the result should
    hold no active account for them (devices: no device assigned)."""
    if not e.employed(t):
        return {}
    c = settings().company
    p = c["departments"][e.dept_at(t)]
    base = c["base_licences"]
    out = {
        "entra": {"account"} | {f"group:{g}" for g in p["entra"]} | {f"lic:{x}" for x in base["entra"] + p["m365"]},
        "google": {"account"} | {f"group:{g}" for g in p["google"]} | {f"lic:{x}" for x in base["google"]},
        "slack": {"account"} | {f"channel:{g}" for g in p["slack"]} | {f"lic:{x}" for x in base["slack"]},
        ("jamf" if p["device"] == "mac" else "intune"): {"account", f"device:{p['device']}"},
    }
    for a, b, g in e.temp_grants:
        if a <= t < b:
            out["entra"].add(f"group:{g}")
    if e.ai_requested is not None and t >= e.ai_requested:
        reclaim = int(settings().engine["autopilot"]["reclaim_unused_days"]) * DAY
        if e.ai_uses or t < e.ai_requested + reclaim:
            seat = "CLAUDE" if "claude" in p["ai"] else "COPILOT"
            out["ai"] = {"account", f"lic:{seat}"}
    return out


def _workday(t: int) -> int:
    """Move a time to the next Monday-Friday at the same hour."""
    while (t // DAY) % 7 >= 5:
        t += DAY
    return t


def build(seed: int) -> Company:
    c = settings().company
    hr = c["hr"]
    g = rng(seed, "company")
    weeks = int(c["weeks"])
    horizon = weeks * 7 * DAY
    depts = list(c["departments"])
    shares = np.array([c["departments"][d]["share"] for d in depts])
    shares = shares / shares.sum()
    emps: list[Employee] = []
    used: set[str] = set()

    def new(start: int, contractor: bool) -> Employee:
        while True:
            upn = f"{g.choice(FIRST)}.{g.choice(LAST)}"
            n = 2
            base = upn
            while upn in used:
                upn = f"{base}{n}"
                n += 1
            used.add(upn)
            break
        e = Employee(len(emps), f"{upn}@northwind.example", str(g.choice(depts, p=shares)), contractor, start)
        emps.append(e)
        return e

    for _ in range(int(c["headcount"])):
        e = new(-int(g.integers(30, 2000)) * DAY + 9 * HOUR, bool(g.random() < hr["contractor_share"]))
        e.joiner_known = e.start - 14 * DAY
    active = list(emps)

    for week in range(weeks):
        w0 = week * 7 * DAY
        for _ in range(int(g.poisson(hr["joiners_per_week"]))):
            start = _workday(w0 + int(g.integers(0, 7)) * DAY) + 9 * HOUR
            e = new(start, bool(g.random() < hr["contractor_share"]))
            lo, hi = hr["joiner_notice_days"]
            e.joiner_known = start - int(g.integers(lo, hi + 1)) * DAY - int(g.integers(0, 8)) * HOUR
            active.append(e)
        for _ in range(int(g.poisson(hr["leavers_per_week"]))):
            cand = [x for x in active if x.end is None and x.start < w0]
            if not cand:
                break
            e = cand[int(g.integers(0, len(cand)))]
            last = _workday(w0 + int(g.integers(0, 7)) * DAY)
            e.end = last + 18 * HOUR
            active.remove(e)
            if e.contractor and g.random() < hr["contractor_silent_share"]:
                e.leaver_known = None
            elif g.random() < hr["leaver_late_share"]:
                lo, hi = hr["leaver_late_days"]
                e.leaver_known = e.end + int(g.integers(lo, hi + 1)) * DAY
            else:
                e.leaver_known = e.end - int(g.integers(0, 15)) * DAY
        for _ in range(int(g.poisson(hr["movers_per_week"]))):
            cand = [x for x in active if x.end is None and x.start < w0]
            if not cand:
                break
            e = cand[int(g.integers(0, len(cand)))]
            when = _workday(w0 + int(g.integers(0, 7)) * DAY) + 9 * HOUR
            new_dept = str(g.choice([d for d in depts if d != e.dept_at(when)]))
            e.moves.append((when, new_dept))
            e.move_known.append(when - int(g.integers(-3, 10)) * DAY)

    for e in emps:
        if max(e.start, 0) >= horizon - DAY:
            continue
        if g.random() < 0.3:
            t = int(g.integers(max(e.start, 0), horizon))
            if e.employed(t):
                e.ai_requested = t
                e.ai_uses = bool(g.random() < hr["ai_seat_use_share"])
        if g.random() < 0.05:
            t = int(g.integers(max(e.start, 0), horizon))
            if e.employed(t):
                grp = str(g.choice(c["privileged_groups"]))
                e.temp_grants.append((t, t + 14 * DAY, grp))

    drift = []
    for e in emps:
        if e.employed(0) and g.random() < 0.04:
            drift.append((e.id, "entra", f"group:{g.choice(c['privileged_groups'])}"))
    # a few people who left before t0 still have accounts somewhere
    ghosts = []
    for _ in range(int(0.02 * int(c["headcount"]))):
        e = new(-int(g.integers(400, 2000)) * DAY + 9 * HOUR, False)
        e.end = -int(g.integers(20, 200)) * DAY + 18 * HOUR
        e.leaver_known = e.end
        ghosts.append(e)
        drift.append((e.id, str(g.choice(["entra", "google", "slack"])), "account"))
    return Company(seed, horizon, emps, drift)


def summary(co: Company) -> dict[str, Any]:
    t1 = co.horizon
    return {
        "employees_at_start": sum(e.employed(0) for e in co.employees),
        "employees_at_end": sum(e.employed(t1 - 1) for e in co.employees),
        "joiners": sum(0 <= e.start < t1 for e in co.employees),
        "leavers": sum(e.end is not None and 0 <= e.end < t1 for e in co.employees),
        "movers": sum(len([m for m in e.moves if 0 <= m[0] < t1]) for e in co.employees),
        "silent_contract_ends": sum(e.end is not None and 0 <= e.end < t1 and e.leaver_known is None for e in co.employees),
        "late_leaver_records": sum(
            e.end is not None and 0 <= e.end < t1 and e.leaver_known is not None and e.leaver_known > e.end for e in co.employees
        ),
    }


def payload(e: Employee) -> dict[str, Any]:
    """The HR record the engine sees (no ground truth about late or silent records)."""
    return {"id": e.id, "upn": e.upn, "dept": e.dept, "contractor": e.contractor, "start": e.start, "end": e.end}
