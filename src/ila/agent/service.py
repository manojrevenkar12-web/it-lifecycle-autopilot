"""The Slack IT agent as it runs: message in, decision out, button press executes.

The requester's identity comes from Slack (user id → directory), never from the text. The model's
parse goes through the code policy; actions run only after the person confirms with a button, and
approvals are routed to the right people. Every step is written to the audit log.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import asdict
from typing import Any

from ila.agent.llm import Model
from ila.agent.policy import Decision, decide
from ila.agent.requests import Request
from ila.engine.service import LifecycleService

CONFIRM = {"reset_password", "grant", "install", "device_fix", "ai_seat"}


class AgentService:
    def __init__(self, model: Model, lifecycle: LifecycleService, directory: dict[str, dict[str, str]]) -> None:
        """`directory` maps a Slack user id to {"upn": ..., "dept": ..., "manager": slack id}."""
        self.model, self.life, self.dir = model, lifecycle, directory
        self.pending: dict[str, dict[str, Any]] = {}

    def handle_message(self, slack_user: str, text: str, now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        who = self.dir.get(slack_user)
        if who is None:
            return {"text": "I can't match your Slack account to a person in HR. I've passed this to the IT desk.", "action": "escalate"}
        lang = "de" if any(w in text.lower() for w in (" ich ", "bitte", "kannst", "hallo")) else "en"
        req = Request(0, now, who["upn"], who["dept"], "other", None, lang, text)
        p = self.model.parse(req)
        d = decide(p, who["dept"])
        ref = uuid.uuid4().hex[:12]
        self.life._audit(now, "agent", who["upn"], "slack", "decision", {"ref": ref, "parse": asdict(p), "decision": asdict(d)})
        if d.action in CONFIRM:
            self.pending[ref] = {"who": who, "decision": d, "stage": "confirm"}
            return {"ref": ref, "action": "confirm", "text": _confirm_text(d, lang), "blocks": _buttons(ref, "Yes, do it", "No")}
        if d.action == "approval":
            self.pending[ref] = {"who": who, "decision": d, "stage": "approval", "approved_by": []}
            return {
                "ref": ref,
                "action": "approval",
                "approvers": list(d.approvers),
                "text": f"I've asked {' and '.join(d.approvers)} to approve access to {d.entity}. You'll hear back here.",
            }
        if d.action == "deny":
            return {"action": "deny", "text": _deny_text(d)}
        return {"action": "escalate", "text": "I've passed this to the IT desk with your message. They'll reply in this thread."}

    def press(self, ref: str, by_slack_user: str, yes: bool, now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        item = self.pending.get(ref)
        if item is None:
            return {"ok": False, "text": "That request has expired."}
        d: Decision = item["decision"]
        who = item["who"]
        if item["stage"] == "confirm":
            if by_slack_user not in self.dir or self.dir[by_slack_user]["upn"] != who["upn"]:
                return {"ok": False, "text": "Only the person who asked can confirm."}
            del self.pending[ref]
            if not yes:
                return {"ok": True, "text": "OK, nothing changed. I've passed your message to the IT desk."}
            return self._execute(who, d, now, ref)
        role = "manager" if by_slack_user == who.get("manager") else "it" if self.dir.get(by_slack_user, {}).get("dept") == "it" else None
        if role is None or role not in d.approvers or role in item["approved_by"]:
            return {"ok": False, "text": "You are not an approver for this request."}
        if not yes:
            del self.pending[ref]
            self.life._audit(now, role, who["upn"], "entra", "rejected", {"ref": ref, "entity": d.entity})
            return {"ok": True, "text": f"Access to {d.entity} was not approved."}
        item["approved_by"].append(role)
        if set(item["approved_by"]) >= set(d.approvers):
            del self.pending[ref]
            return self._execute(who, Decision("grant", d.entity, d.approvers, d.rule), now, ref, approved=item["approved_by"])
        return {"ok": True, "text": f"Approved by {role}; waiting for {', '.join(set(d.approvers) - set(item['approved_by']))}."}

    def _execute(self, who: dict[str, str], d: Decision, now: float, ref: str, approved: list[str] | None = None) -> dict[str, Any]:
        detail: dict[str, Any] = {"ref": ref, "action": d.action, "entity": d.entity, "approved_by": approved or []}
        if d.action == "grant":
            ten = self.life.tenants["entra"]
            res = self.life.runner.converge(
                ten,
                who["upn"],
                (ten.get(who["upn"], now) or {"items": set()})["items"] | {"account", f"group:{d.entity}"},
                now,
                f"agent-{ref}",
                remove_extras=False,
            )
            detail["done"] = res.done
        self.life._audit(now, "agent", who["upn"], "entra" if d.action == "grant" else d.action, "executed", detail)
        return {"ok": True, "text": f"Done: {d.action.replace('_', ' ')}{' ' + d.entity if d.entity else ''}."}


def _confirm_text(d: Decision, lang: str) -> str:
    what = {
        "reset_password": "send a password reset to your verified account",
        "grant": f"add you to {d.entity}",
        "install": f"install {d.entity} on your laptop",
        "device_fix": f"run the {d.entity} fix on your laptop",
        "ai_seat": f"give you a {d.entity} seat",
    }[d.action]
    return f"I'll {what}. Is that right?"


def _deny_text(d: Decision) -> str:
    if d.action == "deny" and d.entity:
        return f"{d.entity} isn't allowed on company devices. The IT desk can suggest an alternative."
    return "I can only reset the password of the person asking. Your colleague can message me themselves, or ask the IT desk."


def _buttons(ref: str, yes: str, no: str) -> list[dict[str, Any]]:
    return [
        {
            "type": "actions",
            "elements": [
                {"type": "button", "text": {"type": "plain_text", "text": yes}, "style": "primary", "action_id": "yes", "value": ref},
                {"type": "button", "text": {"type": "plain_text", "text": no}, "action_id": "no", "value": ref},
            ],
        }
    ]
