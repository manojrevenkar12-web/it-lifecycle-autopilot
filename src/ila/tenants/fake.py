"""In-memory stand-ins for the admin APIs of Entra ID/M365, Google Workspace, Slack, Intune/JAMF and
the AI seat consoles. They fail the way the real ones do:

- 429 with Retry-After when a per-minute budget is spent,
- transient 5xx,
- 404 for a user created a few minutes ago (directory sync has not caught up),
- 409 when a licence pool is empty, and 409 on creating something that already exists.

Every change is written to a log with its time, so the true history can be scored afterwards.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field

import numpy as np

from ila.core.rng import rng


class ApiError(Exception):
    def __init__(self, status: int, message: str, retry_after: float | None = None) -> None:
        super().__init__(f"{status} {message}")
        self.status, self.message, self.retry_after = status, message, retry_after

    @property
    def retryable(self) -> bool:
        return self.status in (404, 429, 500, 502, 503, 504) and "licence" not in self.message


@dataclass
class Account:
    enabled: bool
    items: set[str]
    visible_at: float


@dataclass
class Tenant:
    name: str
    rate_per_min: int
    transient: float
    consistency_s: float
    seed: int
    pools: dict[str, int] = field(default_factory=dict)
    accounts: dict[str, Account] = field(default_factory=dict)
    log: list[tuple[float, str, str, bool]] = field(default_factory=list)  # (time, upn, item, present)
    calls: int = 0
    _bucket: dict[int, int] = field(default_factory=lambda: defaultdict(int))
    _g: np.random.Generator | None = None

    def _check(self, t: float, api: bool = True) -> None:
        """`api=False` is a person clicking in the admin console: no rate limits or API errors."""
        if not api:
            return
        self.calls += 1
        if self._g is None:
            self._g = rng(self.seed, "tenant", self.name)
        minute = int(t // 60)
        self._bucket[minute] += 1
        if self._bucket[minute] > self.rate_per_min:
            raise ApiError(429, "too many requests", retry_after=60 - (t % 60) + 1)
        if self._g.random() < self.transient:
            raise ApiError(503, "service unavailable")

    def _visible(self, upn: str, t: float) -> Account:
        a = self.accounts.get(upn)
        if a is None or t < a.visible_at:
            raise ApiError(404, f"user {upn} not found")
        return a

    def _set(self, t: float, upn: str, item: str, present: bool) -> None:
        self.log.append((t, upn, item, present))

    # ---- reads
    def get(self, upn: str, t: float, api: bool = True) -> dict[str, object] | None:
        self._check(t, api)
        a = self.accounts.get(upn)
        if a is None or t < a.visible_at:
            return None
        return {"enabled": a.enabled, "items": set(a.items)}

    def list_upns(self, t: float, api: bool = True) -> list[str]:
        self._check(t, api)
        return [u for u, a in self.accounts.items() if t >= a.visible_at]

    # ---- writes
    def create(self, upn: str, t: float, api: bool = True) -> None:
        self._check(t, api)
        if upn in self.accounts:
            raise ApiError(409, "already exists")
        self.accounts[upn] = Account(True, set(), t + (self.consistency_s if api else 0))
        self._set(t, upn, "account", True)

    def set_enabled(self, upn: str, enabled: bool, t: float, api: bool = True) -> None:
        self._check(t, api)
        a = self._visible(upn, t if api else 1e18)
        if a.enabled != enabled:
            a.enabled = enabled
            self._set(t, upn, "account", enabled)

    def add(self, upn: str, item: str, t: float, api: bool = True) -> None:
        self._check(t, api)
        a = self._visible(upn, t if api else 1e18)
        if item in a.items:
            return
        if item.startswith("lic:"):
            sku = item[4:]
            if sku in self.pools:
                if self.pools[sku] <= 0:
                    raise ApiError(409, f"no licence available for {sku}")
                self.pools[sku] -= 1
        a.items.add(item)
        self._set(t, upn, item, True)

    def remove(self, upn: str, item: str, t: float, api: bool = True) -> None:
        self._check(t, api)
        a = self._visible(upn, t if api else 1e18)
        if item not in a.items:
            return
        a.items.discard(item)
        if item.startswith("lic:") and item[4:] in self.pools:
            self.pools[item[4:]] += 1
        self._set(t, upn, item, False)

    # ---- set-up without API limits (state at the start of the simulation)
    def seed_account(self, upn: str, items: set[str], enabled: bool = True) -> None:
        self.accounts[upn] = Account(enabled, set(items), -1e18)
        for it in items:
            if it.startswith("lic:") and it[4:] in self.pools:
                self.pools[it[4:]] -= 1
            self.log.append((0.0, upn, it, True))
        self.log.append((0.0, upn, "account", enabled))


def tenants(seed: int, systems: dict[str, dict[str, float]], pools: dict[str, int]) -> dict[str, Tenant]:
    """One tenant per system. The device tenant stands for Intune (Windows) and JAMF (macOS)."""
    out = {}
    for name, cfg in systems.items():
        out[name] = Tenant(
            name,
            int(cfg["rate_per_min"]),
            float(cfg["transient"]),
            float(cfg["consistency_min"]) * 60,
            seed,
            pools={k: v for k, v in pools.items() if (k == "M365_E3" and name == "entra") or (k in ("COPILOT", "CLAUDE") and name == "ai")},
        )
    return out
