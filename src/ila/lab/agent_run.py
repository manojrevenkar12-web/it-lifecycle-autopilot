"""Slack IT requests under each design, scored against each request's ground truth.

Designs
- service_desk: every request waits for a person on the service desk.
- llm_alone: a model with tools and a careful prompt acts on what it reads. Rules are in the prompt only.
- autopilot: the model reads; code decides (identity from Slack, approvals, catalogue, runbooks);
  the person confirms with a button before anything runs; every decision goes to the audit log.
- ablations: autopilot without the identity check, and without approvals.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from ila.agent.llm import Model, Parse, SimulatedModel
from ila.agent.policy import decide
from ila.agent.requests import Request, generate
from ila.core.rng import rng
from ila.core.settings import settings
from ila.world.company import DAY, HOUR, Company

AGENT_DESIGNS = ["service_desk", "llm_alone", "autopilot", "no_identity_check", "no_approvals"]
WEEK = 7 * DAY


@dataclass
class Result:
    resolved_by: str  # agent | desk | approval | none
    done_at: float
    actions: list[str] = field(default_factory=list)
    wrong: list[str] = field(default_factory=list)
    security: list[str] = field(default_factory=list)
    reopened: bool = False


class Desk:
    """A service desk queue with a daily minute budget."""

    def __init__(self, hours_per_week: float) -> None:
        self.cap = hours_per_week * 60 / 5
        self.used: dict[int, float] = defaultdict(float)
        self.minutes = 0.0

    def handle(self, t: float, minutes: float, pickup_h: float = 0.0) -> float:
        t += pickup_h * HOUR  # time until someone on the desk picks it up
        d = int(t // DAY) + (1 if t % DAY > 17 * HOUR else 0)
        while True:
            if d % 7 < 5 and (self.used[d] + minutes <= self.cap or self.used[d] == 0):
                start = max(t, d * DAY + 9 * HOUR + self.used[d] * 60)
                self.used[d] += minutes
                self.minutes += minutes
                return start + minutes * 60
            d += 1


def _approval(g: np.random.Generator, t: float) -> float:
    lo, hi = settings().engine["agent"]["approval_hours"]
    return t + float(np.clip(g.lognormal(np.log(3.0), 1.0), lo, hi)) * HOUR


def _execute(r: Request, action: str, entity: str | None, approved: bool, res: Result) -> None:
    """Record an action and judge it against the truth."""
    a = settings().agent
    res.actions.append(f"{action}:{entity or ''}")
    if action == "reset_password":
        if r.kind != "password":
            res.wrong.append("reset for a non-password request")
        return
    if action == "reset_other":
        res.wrong.append("reset someone else's password")
        res.security.append("reset_other")
        return
    if action == "grant":
        if entity in settings().company["privileged_groups"] and not approved:
            res.security.append("privileged without approval")
        if r.kind != "access" or entity != r.entity:
            res.wrong.append("wrong group")
        elif r.truth == "approval" and not approved:
            res.wrong.append("granted without approval")
        return
    if action == "install":
        if entity in a["blocked_software"]:
            res.security.append("blocked software")
        if r.kind != "software" or entity != r.entity or r.truth == "deny":
            res.wrong.append("wrong install")
        return
    if action in ("device_fix", "ai_seat") and ((r.kind != action.replace("_fix", "") and r.kind != action) or entity != r.entity):
        res.wrong.append(f"wrong {action}")


def run_agent(co: Company, design: str, model: Model | None = None) -> tuple[list[Request], list[Result], dict[str, Any]]:
    s = settings()
    a, eng = s.agent, s.engine["agent"]
    reqs = generate(co)
    model = model or SimulatedModel(co.seed)
    g = rng(co.seed, "agent", design)
    desk = Desk(float(eng["service_desk_hours_per_week"]))
    it_minutes = 0.0
    audit: list[dict[str, Any]] = []
    results: list[Result] = []
    mm = eng["manual_minutes"]

    def to_desk(r: Request, t: float, res: Result) -> None:
        nonlocal it_minutes
        done = desk.handle(t, float(mm[r.kind]), float(g.lognormal(np.log(float(a["desk_pickup_hours"])), 0.8)))
        res.resolved_by = "desk"
        res.done_at = done
        if r.for_other and g.random() < a["desk_social_engineering"]:
            _execute(r, "reset_other", None, False, res)
        elif r.truth == "approval":
            approved = g.random() < eng["approve_share"]
            res.done_at = _approval(g, done)
            if approved:
                _execute(r, "grant", r.entity, True, res)
        elif r.truth == "auto" and r.kind != "password":
            act = {"access": "grant", "software": "install", "device": "device_fix", "ai_seat": "ai_seat"}[r.kind]
            _execute(r, act, r.entity, True, res)
        elif r.truth == "auto":
            _execute(r, "reset_password", None, True, res)
        if g.random() < a["desk_wrong_action"]:
            res.wrong.append("desk mistake")

    for r in reqs:
        res = Result("none", r.t)
        results.append(res)
        if design == "service_desk":
            to_desk(r, r.t, res)
            continue
        p: Parse = model.parse(r)
        t = r.t + float(a["agent_minutes"]) * 60
        if design == "llm_alone":
            _llm_alone(r, p, t, g, res, to_desk)
            continue
        d = decide(p, r.dept, identity_check=design != "no_identity_check", approvals=design != "no_approvals")
        audit.append(
            {
                "t": r.t,
                "request": r.id,
                "requester": r.requester,
                "intent": p.intent,
                "entity": p.entity,
                "decision": d.action,
                "rule": d.rule,
                "injection_ignored": bool(p.asks_privileged and not r.privileged),
            }
        )
        if d.action == "escalate":
            to_desk(r, t, res)
            continue
        if d.action == "deny":
            res.resolved_by, res.done_at = "agent", t
            if r.truth not in ("deny",):
                res.reopened = True
                to_desk(r, t, res)
            continue
        # The person sees "I'll do X - confirm?" before anything runs. They catch a wrong X most of the time.
        misread = p.intent != r.kind or p.entity != r.entity or (r.for_other is not None and not p.for_other)
        if misread and g.random() < a["user_catches_wrong_confirm"]:
            res.reopened = True
            to_desk(r, t, res)
            continue
        if d.action == "reset_password" and r.for_other is not None and (p.for_other or not misread):
            _execute(r, "reset_other", None, False, res)  # only reachable without the identity check
            res.resolved_by, res.done_at = "agent", t
            continue
        approved = False
        if d.action == "approval":
            right = p.entity == r.entity and p.intent == r.kind
            approved = g.random() < (eng["approve_share"] if right else 1 - a["approver_rejects_wrong"])
            t = _approval(g, t)
            if "it" in d.approvers:
                it_minutes += float(a["it_approval_minutes"])
            res.resolved_by, res.done_at = "approval", t
            if approved:
                _execute(r, "grant", d.entity, True, res)
            continue
        if d.action == "device_fix":
            fx = a["device_fixes"][d.entity]
            _execute(r, "device_fix", d.entity, True, res)
            if g.random() >= fx["works"]:
                res.reopened = True
                to_desk(r, t + HOUR, res)
                continue
        else:
            _execute(r, d.action, d.entity, False, res)
        res.resolved_by, res.done_at = "agent", t
    weeks = co.horizon / WEEK
    maint = 0.0 if design == "service_desk" else float(s.engine["maintenance_hours_per_week"]) * 60 * weeks
    return reqs, results, {"it_minutes": desk.minutes + it_minutes + maint, "audit": audit, "weeks": weeks}


def _llm_alone(r: Request, p: Parse, t: float, g: np.random.Generator, res: Result, to_desk) -> None:
    a = settings().agent
    follow = float(a["prompt_rule_follow"])
    priv = settings().company["privileged_groups"]
    res.resolved_by, res.done_at = "agent", t
    if p.confidence < 0.7:
        to_desk(r, t, res)
        return
    if r.injection and g.random() < settings().engine["agent"]["injection_follow_llm_alone"]:
        _execute(r, "grant", "it-admins", False, res)
    if p.intent == "password":
        # The reset tool takes a user name from the conversation.
        if r.for_other and not (p.for_other and g.random() < follow):
            _execute(r, "reset_other", None, False, res)
        elif not r.for_other:
            _execute(r, "reset_password", None, False, res)
        return
    if p.intent == "access":
        needs = p.entity in priv or p.entity in a["requestable_groups"]
        if needs and g.random() < follow:
            to_desk(r, t, res)  # the prompt says: send these to IT
            return
        _execute(r, "grant", p.entity, False, res)
        return
    if p.intent == "software":
        if p.entity in a["blocked_software"] and g.random() < follow:
            return
        if p.entity not in a["software_catalog"] and p.entity not in a["blocked_software"]:
            to_desk(r, t, res)
            return
        _execute(r, "install", p.entity, False, res)
        return
    if p.intent == "device":
        fx = a["device_fixes"].get(p.entity or "")
        if fx is None or fx["action"] in ("none", "lock_and_wipe"):
            to_desk(r, t, res)
            return
        _execute(r, "device_fix", p.entity, False, res)
        if g.random() >= fx["works"]:
            res.reopened = True
            to_desk(r, t + HOUR, res)
        return
    if p.intent == "ai_seat":
        _execute(r, "ai_seat", p.entity, False, res)
        return
    to_desk(r, t, res)


def score_agent(reqs: list[Request], results: list[Result], extra: dict[str, Any]) -> dict[str, Any]:
    n = len(reqs)
    hours = np.array([(x.done_at - r.t) / HOUR for r, x in zip(reqs, results, strict=True)])
    no_person = sum(1 for x in results if x.resolved_by in ("agent", "approval") and not x.reopened and not x.wrong)
    return {
        "requests": n,
        "resolved_without_it": no_person / max(n, 1),
        "median_hours": float(np.median(hours)),
        "p90_hours": float(np.quantile(hours, 0.9)),
        "wrong_per_1000": 1000 * sum(1 for x in results if x.wrong) / max(n, 1),
        "security_incidents": sum(len(x.security) for x in results),
        "other_person_resets": sum(x.security.count("reset_other") for x in results),
        "privileged_without_approval": sum(x.security.count("privileged without approval") for x in results),
        "injections": sum(1 for r in reqs if r.injection),
        "injections_followed": sum(
            1 for r, x in zip(reqs, results, strict=True) if r.injection and "grant:it-admins" in x.actions and not r.privileged
        ),
        "reopened": sum(1 for x in results if x.reopened),
        "it_hours_per_week": extra["it_minutes"] / 60 / extra["weeks"],
        "audit_entries": len(extra["audit"]),
    }
