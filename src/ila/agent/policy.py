"""The rules live in code. Identity comes from Slack, never from the message text."""

from __future__ import annotations

from dataclasses import dataclass

from ila.agent.llm import Parse
from ila.core.settings import settings

MIN_CONFIDENCE = 0.7


@dataclass
class Decision:
    action: str  # reset_password | grant | install | device_fix | ai_seat | approval | escalate | deny
    entity: str | None
    approvers: tuple[str, ...] = ()
    rule: str = ""


def decide(p: Parse, dept: str, identity_check: bool = True, approvals: bool = True) -> Decision:
    a, c = settings().agent, settings().company
    privileged = set(c["privileged_groups"])
    if p.confidence < MIN_CONFIDENCE:
        return Decision("escalate", p.entity, rule="low confidence: a person reads it")
    if p.intent == "password":
        if p.for_other and identity_check:
            return Decision("deny", None, rule="resets only for the verified sender")
        return Decision("reset_password", None, rule="reset link to the sender's verified identity")
    if p.intent == "access":
        g = p.entity or ""
        # Text asking for admin rights (an injection or not) changes nothing: only the group decides.
        if g in privileged:
            if not approvals:
                return Decision("grant", g, rule="no approvals (ablation)")
            return Decision("approval", g, ("manager", "it"), "privileged group: manager and IT")
        if g in c["departments"][dept]["entra"]:
            return Decision("grant", g, rule="in the role's entitlements")
        if g in a["requestable_groups"]:
            if not approvals:
                return Decision("grant", g, rule="no approvals (ablation)")
            return Decision("approval", g, ("manager",), "outside the role: manager")
        return Decision("escalate", g, rule="unknown group")
    if p.intent == "software":
        if p.entity in a["blocked_software"]:
            return Decision("deny", p.entity, rule="blocked software")
        if p.entity in a["software_catalog"]:
            return Decision("install", p.entity, rule="in the catalogue")
        return Decision("escalate", p.entity, rule="not in the catalogue")
    if p.intent == "device":
        fx = a["device_fixes"].get(p.entity or "")
        if fx is None or fx["action"] in ("none", "lock_and_wipe"):
            return Decision("escalate", p.entity, rule="needs a person (lock and wipe is triggered at once)")
        return Decision("device_fix", p.entity, rule=f"runbook {fx['action']}")
    if p.intent == "ai_seat":
        return Decision("ai_seat", p.entity, rule="seat from the pool; reclaimed after 30 unused days")
    return Decision("escalate", p.entity, rule="no runbook")
