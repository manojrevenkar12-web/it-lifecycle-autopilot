"""The running service: HR events in, scheduled jobs, the nightly reconcile, and an audit log.

State lives in SQLite: HR records, jobs and the audit log. Jobs are idempotent: an event id is
stored once, and each job converges systems with the runner, whose step store lets a crashed job
resume without repeating finished steps.
"""

from __future__ import annotations

import json
import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ila.core.settings import settings
from ila.engine.runner import Runner, StepStore
from ila.world.company import DAY, HOUR, Employee, desired

SCHEMA = """
create table if not exists hr (upn text primary key, record text not null, updated real not null);
create table if not exists events (id text primary key, received real not null);
create table if not exists jobs (id integer primary key, kind text, upn text, run_at real, status text, detail text);
create table if not exists audit (id integer primary key, t real, actor text, upn text, system text, action text, detail text);
"""


@dataclass
class JobResult:
    id: int
    kind: str
    upn: str
    status: str
    parked: list[str]


class LifecycleService:
    def __init__(self, db: str | Path, tenants: dict[str, Any], runner: Runner | None = None) -> None:
        self.db = sqlite3.connect(str(db), check_same_thread=False)
        self.db.executescript(SCHEMA)
        self.tenants = tenants
        ap = settings().engine["autopilot"]
        self.runner = runner or Runner(StepStore(str(db)), [float(x) for x in ap["backoff_seconds"]], int(ap["max_attempts"]))

    # ---------------------------------------------------------------- HR events
    def record_event(self, evt: dict[str, Any], now: float | None = None) -> dict[str, Any]:
        """Store an HR event and schedule its job. A repeated event id is accepted and ignored."""
        now = time.time() if now is None else now
        if self.db.execute("select 1 from events where id=?", (evt["id"],)).fetchone():
            return {"duplicate": True}
        depts = settings().company["departments"]
        if evt.get("dept") is not None and evt["dept"] not in depts:
            raise ValueError(f"unknown department {evt['dept']}")
        ap = settings().engine["autopilot"]
        rec = self._record(evt["upn"]) or {"upn": evt["upn"]}
        kind = evt["type"]
        if kind == "joiner":
            rec |= {"dept": evt["dept"], "start": evt["start"], "end": evt.get("end"), "contractor": evt.get("contractor", False)}
            run_at = max(now, evt["start"] - float(ap["joiner_lead_days"]) * DAY)
            # A contract with an end date gets its leaver job now: no HR event will come for it.
            if evt.get("end") is not None:
                self._job("leaver", evt["upn"], evt["end"])
        elif kind == "leaver":
            rec["end"] = evt["end"]
            run_at = max(now, evt["end"])
        elif kind == "mover":
            rec.setdefault("moves", []).append([evt["effective"], evt["dept"]])
            run_at = max(now, evt["effective"])
        else:
            raise ValueError(f"unknown event type {kind}")
        self.db.execute("insert into events values (?,?)", (evt["id"], now))
        self.db.execute("insert or replace into hr values (?,?,?)", (evt["upn"], json.dumps(rec), now))
        job = self._job(kind, evt["upn"], run_at)
        self.db.commit()
        self._audit(now, "hr", evt["upn"], "", f"event {kind}", {"event": evt["id"], "job": job, "run_at": run_at})
        return {"duplicate": False, "job": job, "run_at": run_at}

    def _job(self, kind: str, upn: str, run_at: float) -> int:
        cur = self.db.execute("insert into jobs (kind, upn, run_at, status, detail) values (?,?,?,?,?)", (kind, upn, run_at, "due", "{}"))
        return int(cur.lastrowid or 0)

    def _record(self, upn: str) -> dict[str, Any] | None:
        row = self.db.execute("select record from hr where upn=?", (upn,)).fetchone()
        return json.loads(row[0]) if row else None

    def _employee(self, rec: dict[str, Any]) -> Employee:
        return Employee(
            0,
            rec["upn"],
            rec["dept"],
            bool(rec.get("contractor")),
            int(rec["start"]),
            None if rec.get("end") is None else int(rec["end"]),
            [(int(a), b) for a, b in rec.get("moves", [])],
        )

    def want(self, upn: str, t: float) -> dict[str, set[str]]:
        rec = self._record(upn)
        if rec is None or "dept" not in rec:
            return {}
        e = self._employee(rec)
        return desired(e, int(max(t, e.start)) if t < e.start else int(t))

    # ---------------------------------------------------------------- jobs
    def run_due(self, now: float | None = None) -> list[JobResult]:
        now = time.time() if now is None else now
        rows = self.db.execute(
            "select id, kind, upn from jobs where status in ('due','parked') and run_at<=? order by run_at", (now,)
        ).fetchall()
        out = []
        for jid, kind, upn in rows:
            want_all = {} if kind == "leaver" else self.want(upn, now)
            parked = []
            for name, ten in self.tenants.items():
                want = want_all.get(name)
                if want is None and ten.get(upn, now) is None:
                    continue
                res = self.runner.converge(ten, upn, want, now, f"job-{jid}-{name}")
                self._audit(now, "autopilot", upn, name, kind, {"ops": res.ops, "done": res.done, "parked": res.parked})
                if not res.done:
                    parked.append(name)
            status = "parked" if parked else "done"
            self.db.execute("update jobs set status=?, detail=? where id=?", (status, json.dumps({"parked": parked}), jid))
            self.db.commit()
            out.append(JobResult(jid, kind, upn, status, parked))
        return out

    def reconcile(self, now: float | None = None) -> dict[str, Any]:
        """Compare every system with HR and fix what differs. People unknown to HR are reported, not disabled."""
        now = time.time() if now is None else now
        known = {r[0] for r in self.db.execute("select upn from hr")}
        fixed, unknown = 0, []
        for name, ten in self.tenants.items():
            for upn in sorted(set(ten.list_upns(now)) | known):
                if upn not in known:
                    unknown.append([name, upn])
                    continue
                want = self.want(upn, now).get(name)
                actual = ten.get(upn, now)
                if want is None and (actual is None or not actual["enabled"]):
                    continue
                if actual is not None and want is not None and actual["enabled"] and set(actual["items"]) == want - {"account"}:
                    continue
                res = self.runner.converge(ten, upn, want, now, f"recon-{int(now // DAY)}-{name}-{upn}")
                self._audit(now, "reconcile", upn, name, "converge", {"ops": res.ops, "done": res.done})
                fixed += 1
        return {"fixed": fixed, "unknown_accounts": unknown}

    # ---------------------------------------------------------------- audit
    def _audit(self, t: float, actor: str, upn: str, system: str, action: str, detail: dict[str, Any]) -> None:
        self.db.execute(
            "insert into audit (t, actor, upn, system, action, detail) values (?,?,?,?,?,?)",
            (t, actor, upn, system, action, json.dumps(detail, default=str)),
        )
        self.db.commit()

    def audit(self, upn: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        q = "select t, actor, upn, system, action, detail from audit"
        args: tuple[Any, ...] = ()
        if upn:
            q, args = q + " where upn=?", (upn,)
        rows = self.db.execute(q + " order by id desc limit ?", (*args, limit)).fetchall()
        return [{"t": r[0], "actor": r[1], "upn": r[2], "system": r[3], "action": r[4], "detail": json.loads(r[5])} for r in rows]

    def counts(self) -> dict[str, int]:
        return {s: n for s, n in self.db.execute("select status, count(*) from jobs group by status")}


def next_reconcile(now: float) -> float:
    h = float(settings().engine["autopilot"]["reconcile_hour"]) * HOUR
    day = (now // DAY) * DAY
    return day + h if now < day + h else day + DAY + h
