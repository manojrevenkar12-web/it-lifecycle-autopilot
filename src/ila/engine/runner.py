"""Converge one person's state in one system to what it should be, safely.

Read the current state, work out the operations, apply each one, and survive the API:
- honour Retry-After on 429, back off on 5xx and on 404 for a user the directory has not synced yet,
- treat "already exists" as done, so a repeated run never creates twice,
- record every finished operation in a SQLite step store, so a run that crashed half way resumes
  where it stopped,
- park the run (and alert a person) when a call keeps failing or cannot succeed (no licence left).
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field

from ila.tenants.fake import ApiError, Tenant

LATENCY_S = 0.4


class Crash(RuntimeError):
    """Raised by tests to stop a run part way."""


@dataclass
class Outcome:
    done: bool
    t: float
    calls: int = 0
    ops: list[str] = field(default_factory=list)
    parked: str | None = None


class StepStore:
    """Finished operations per workflow; lets a crashed run resume without repeating itself."""

    def __init__(self, path: str = ":memory:") -> None:
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute(
            "CREATE TABLE IF NOT EXISTS steps (wf TEXT, system TEXT, op TEXT, item TEXT, t REAL, PRIMARY KEY (wf, system, op, item))"
        )

    def done(self, wf: str, system: str, op: str, item: str) -> bool:
        row = self.db.execute("SELECT 1 FROM steps WHERE wf=? AND system=? AND op=? AND item=?", (wf, system, op, item)).fetchone()
        return row is not None

    def mark(self, wf: str, system: str, op: str, item: str, t: float) -> None:
        self.db.execute("INSERT OR IGNORE INTO steps VALUES (?,?,?,?,?)", (wf, system, op, item, t))
        self.db.commit()

    def count(self, wf: str | None = None) -> int:
        if wf is None:
            return int(self.db.execute("SELECT COUNT(*) FROM steps").fetchone()[0])
        return int(self.db.execute("SELECT COUNT(*) FROM steps WHERE wf=?", (wf,)).fetchone()[0])


def plan(actual: dict[str, object] | None, want: set[str] | None, remove_extras: bool) -> list[tuple[str, str]]:
    """Operations to move `actual` to `want`. `want=None` means the person should have no active access."""
    ops: list[tuple[str, str]] = []
    if want:
        if actual is None:
            ops.append(("create", "account"))
            have: set[str] = set()
        else:
            if not actual["enabled"]:
                ops.append(("enable", "account"))
            have = set(actual["items"])  # type: ignore[call-overload]
        ops += [("add", i) for i in sorted(want - {"account"} - have)]
        if remove_extras:
            ops += [("remove", i) for i in sorted(have - want)]
    elif actual is not None and actual["enabled"]:
        # licences go back to the pool; the account is disabled (devices: retired)
        ops += [("remove", i) for i in sorted(set(actual["items"])) if i.startswith("lic:")]  # type: ignore[call-overload]
        ops.append(("disable", "account"))
    return ops


class Runner:
    def __init__(
        self,
        store: StepStore,
        backoff: Sequence[float],
        max_attempts: int,
        crash_after_calls: int | None = None,
        sleep: Callable[[float], None] | None = None,
    ) -> None:
        """`sleep` is time.sleep against real APIs; in simulation the wait only moves the clock."""
        self.store, self.backoff, self.max_attempts = store, list(backoff), max_attempts
        self.sleep = sleep
        self.crash_after_calls = crash_after_calls
        self._calls = 0

    def _call(self, fn, t: float) -> tuple[float, object]:
        """Call `fn(t)` with retries. Returns (time after the call, result). Raises ApiError to park."""
        attempt = 0
        while True:
            self._calls += 1
            if self.crash_after_calls is not None and self._calls > self.crash_after_calls:
                raise Crash("simulated crash")
            try:
                return t + LATENCY_S, fn(t)
            except ApiError as e:
                if not e.retryable or attempt + 1 >= self.max_attempts:
                    raise
                wait = e.retry_after if e.retry_after else self.backoff[min(attempt, len(self.backoff) - 1)]
                if self.sleep is not None:
                    self.sleep(wait)
                t += LATENCY_S + wait
                attempt += 1

    def converge(self, tenant: Tenant, upn: str, want: set[str] | None, t: float, wf: str, remove_extras: bool = True) -> Outcome:
        out = Outcome(False, t)
        try:
            t, actual = self._call(lambda tt: tenant.get(upn, tt), t)
            for op, item in plan(actual, want, remove_extras):  # type: ignore[arg-type]
                if self.store.done(wf, tenant.name, op, item):
                    continue
                try:
                    if op == "create":
                        t, _ = self._call(lambda tt: tenant.create(upn, tt), t)
                    elif op == "enable":
                        t, _ = self._call(lambda tt: tenant.set_enabled(upn, True, tt), t)
                    elif op == "disable":
                        t, _ = self._call(lambda tt: tenant.set_enabled(upn, False, tt), t)
                    elif op == "add":
                        t, _ = self._call(lambda tt, i=item: tenant.add(upn, i, tt), t)
                    else:
                        t, _ = self._call(lambda tt, i=item: tenant.remove(upn, i, tt), t)
                except ApiError as e:
                    if not (op == "create" and e.status == 409):
                        raise
                self.store.mark(wf, tenant.name, op, item, t)
                out.ops.append(f"{op}:{item}")
            out.done = True
        except ApiError as e:
            out.parked = e.message
        out.t = t
        out.calls = self._calls
        return out
