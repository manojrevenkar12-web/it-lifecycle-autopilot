"""HTTP API: HR webhook, Slack events and interactions, jobs, reconcile, audit, health and metrics.

Requests from HR and Slack are verified with HMAC signatures before anything is read.
`ILA_DEMO=1` (the default in the container) wires the fake tenants and the simulated model,
so the service runs without any credentials.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
from collections import Counter
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

from fastapi import FastAPI, HTTPException, Request, Response

from ila.agent.llm import AnthropicModel, SimulatedModel
from ila.agent.service import AgentService
from ila.core.settings import settings
from ila.engine.service import LifecycleService
from ila.tenants.fake import tenants as fake_tenants


def _verify_slack(secret: str, ts: str | None, sig: str | None, body: bytes, now: float) -> None:
    if not ts or not sig or abs(now - float(ts)) > 300:
        raise HTTPException(401, "stale or unsigned Slack request")
    base = f"v0:{ts}:".encode() + body
    want = "v0=" + hmac.new(secret.encode(), base, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(want, sig):
        raise HTTPException(401, "bad Slack signature")


def _verify_hr(secret: str, sig: str | None, body: bytes) -> None:
    want = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    if not sig or not hmac.compare_digest(want, sig):
        raise HTTPException(401, "bad HR signature")


def create_app(
    db: str | Path | None = None,
    directory: dict[str, dict[str, str]] | None = None,
    slack_secret: str | None = None,
    hr_secret: str | None = None,
) -> FastAPI:
    s = settings()
    db = db or os.environ.get("ILA_DB", ":memory:")
    slack_secret = slack_secret or os.environ.get("SLACK_SIGNING_SECRET", "dev-slack-secret")
    hr_secret = hr_secret or os.environ.get("HR_WEBHOOK_SECRET", "dev-hr-secret")
    ts = fake_tenants(0, s.systems["systems"], dict(s.systems["licence_pools"]))
    life = LifecycleService(db, ts)
    model = SimulatedModel(0) if os.environ.get("ANTHROPIC_API_KEY") is None else AnthropicModel()
    agent = AgentService(model, life, directory or {})
    app = FastAPI(title="IT lifecycle autopilot", version="0.1.0")
    app.state.life, app.state.agent = life, agent
    hits: Counter[tuple[str, int]] = Counter()

    @app.middleware("http")
    async def count(request: Request, call_next: Any) -> Response:
        resp: Response = await call_next(request)
        route = request.scope.get("route")
        hits[(getattr(route, "path", request.url.path), resp.status_code)] += 1
        return resp

    @app.get("/healthz")
    def healthz() -> dict[str, Any]:
        return {"ok": True, "systems": sorted(life.tenants), "model": type(model).__name__}

    @app.get("/metrics")
    def metrics() -> Response:
        lines = ["# TYPE ila_http_requests_total counter"]
        lines += [f'ila_http_requests_total{{path="{p}",status="{c}"}} {n}' for (p, c), n in sorted(hits.items())]
        lines.append("# TYPE ila_jobs gauge")
        lines += [f'ila_jobs{{status="{k}"}} {v}' for k, v in sorted(life.counts().items())]
        lines.append("# TYPE ila_api_calls_total counter")
        lines += [f'ila_api_calls_total{{system="{n}"}} {t.calls}' for n, t in sorted(life.tenants.items())]
        return Response("\n".join(lines) + "\n", media_type="text/plain; version=0.0.4")

    @app.post("/v1/hr/events")
    async def hr_event(request: Request) -> dict[str, Any]:
        body = await request.body()
        _verify_hr(hr_secret, request.headers.get("x-hr-signature"), body)
        evt = json.loads(body)
        missing = {"id", "type", "upn"} - set(evt)
        if missing:
            raise HTTPException(422, f"missing {sorted(missing)}")
        try:
            return life.record_event(evt)
        except (KeyError, ValueError) as e:
            raise HTTPException(422, str(e)) from e

    @app.post("/v1/jobs/run")
    def run_jobs(now: float | None = None) -> dict[str, Any]:
        return {"jobs": [r.__dict__ for r in life.run_due(now)]}

    @app.post("/v1/reconcile")
    def reconcile(now: float | None = None) -> dict[str, Any]:
        return life.reconcile(now)

    @app.get("/v1/audit")
    def audit(upn: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        return life.audit(upn, min(limit, 1000))

    @app.post("/slack/events")
    async def slack_events(request: Request) -> dict[str, Any]:
        body = await request.body()
        _verify_slack(
            slack_secret, request.headers.get("x-slack-request-timestamp"), request.headers.get("x-slack-signature"), body, time.time()
        )
        payload = json.loads(body)
        if payload.get("type") == "url_verification":
            return {"challenge": payload["challenge"]}
        ev = payload.get("event", {})
        if ev.get("type") != "message" or ev.get("bot_id") or ev.get("subtype"):
            return {"ok": True}
        return agent.handle_message(ev["user"], ev.get("text", ""))

    @app.post("/slack/interactions")
    async def slack_interactions(request: Request) -> dict[str, Any]:
        body = await request.body()
        _verify_slack(
            slack_secret, request.headers.get("x-slack-request-timestamp"), request.headers.get("x-slack-signature"), body, time.time()
        )
        payload = json.loads(parse_qs(body.decode())["payload"][0])
        action = payload["actions"][0]
        return agent.press(action["value"], payload["user"]["id"], action["action_id"] == "yes")

    return app
