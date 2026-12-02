import hashlib
import hmac
import json
import time
from urllib.parse import urlencode

from fastapi.testclient import TestClient

from ila.api.app import create_app
from ila.world.company import DAY

DIRECTORY = {
    "U1": {"upn": "ann.adler@northwind.example", "dept": "sales", "manager": "U2"},
    "U2": {"upn": "ben.becker@northwind.example", "dept": "sales", "manager": "U9"},
    "U3": {"upn": "ines.it@northwind.example", "dept": "it", "manager": "U9"},
}


def client():
    return TestClient(create_app(":memory:", DIRECTORY, "s3cret", "hr-secret"))


def hr(c, evt):
    body = json.dumps(evt).encode()
    sig = "sha256=" + hmac.new(b"hr-secret", body, hashlib.sha256).hexdigest()
    return c.post("/v1/hr/events", content=body, headers={"x-hr-signature": sig, "content-type": "application/json"})


def slack(c, path, body: bytes, ctype="application/json"):
    ts = str(int(time.time()))
    sig = "v0=" + hmac.new(b"s3cret", f"v0:{ts}:".encode() + body, hashlib.sha256).hexdigest()
    return c.post(path, content=body, headers={"x-slack-request-timestamp": ts, "x-slack-signature": sig, "content-type": ctype})


def test_health_and_metrics():
    c = client()
    assert c.get("/healthz").json()["ok"]
    assert "ila_http_requests_total" in c.get("/metrics").text


def test_hr_webhook_rejects_bad_signature():
    c = client()
    r = c.post("/v1/hr/events", content=b"{}", headers={"x-hr-signature": "sha256=nope"})
    assert r.status_code == 401


def test_joiner_event_provisions_and_leaver_removes():
    c = client()
    now = time.time()
    evt = {"id": "e1", "type": "joiner", "upn": "zoe.new@northwind.example", "dept": "engineering", "start": now + 5 * DAY, "end": None}
    r = hr(c, evt)
    assert r.status_code == 200 and not r.json()["duplicate"]
    assert hr(c, evt).json()["duplicate"]
    jobs = c.post("/v1/jobs/run", params={"now": now + 3 * DAY}).json()["jobs"]
    assert jobs and jobs[0]["status"] == "done"
    life = c.app.state.life
    assert life.tenants["jamf"].accounts["zoe.new@northwind.example"].enabled
    hr(c, {"id": "e2", "type": "leaver", "upn": "zoe.new@northwind.example", "end": now + 40 * DAY})
    c.post("/v1/jobs/run", params={"now": now + 40 * DAY})
    assert not life.tenants["entra"].accounts["zoe.new@northwind.example"].enabled
    assert any(a["action"] == "leaver" for a in c.get("/v1/audit", params={"upn": "zoe.new@northwind.example"}).json())


def test_contract_end_date_schedules_its_own_leaver_job():
    c = client()
    now = time.time()
    hr(
        c,
        {
            "id": "c1",
            "type": "joiner",
            "upn": "kai.temp@northwind.example",
            "dept": "data",
            "start": now,
            "end": now + 20 * DAY,
            "contractor": True,
        },
    )
    c.post("/v1/jobs/run", params={"now": now + 60})
    c.post("/v1/jobs/run", params={"now": now + 20 * DAY})
    assert not c.app.state.life.tenants["google"].accounts["kai.temp@northwind.example"].enabled


def test_reconcile_reports_accounts_unknown_to_hr():
    c = client()
    c.app.state.life.tenants["slack"].seed_account("ghost@northwind.example", set())
    out = c.post("/v1/reconcile", params={"now": 5 * DAY}).json()
    assert ["slack", "ghost@northwind.example"] in out["unknown_accounts"]


def test_slack_url_verification_and_signature():
    c = client()
    assert slack(c, "/slack/events", b'{"type":"url_verification","challenge":"abc"}').json() == {"challenge": "abc"}
    r = c.post("/slack/events", content=b"{}", headers={"x-slack-request-timestamp": str(int(time.time())), "x-slack-signature": "v0=bad"})
    assert r.status_code == 401


def press(c, ref, user, yes=True):
    payload = {"user": {"id": user}, "actions": [{"action_id": "yes" if yes else "no", "value": ref}]}
    return slack(c, "/slack/interactions", urlencode({"payload": json.dumps(payload)}).encode(), "application/x-www-form-urlencoded").json()


def ask(c, user, text, monkey_parse):
    c.app.state.agent.model.parse = monkey_parse
    return slack(c, "/slack/events", json.dumps({"event": {"type": "message", "user": user, "text": text}}).encode()).json()


def test_privileged_request_needs_manager_and_it(monkeypatch):
    from ila.agent.llm import Parse

    c = client()
    out = ask(c, "U1", "add me to erp please", lambda r: Parse("access", "erp", False, 0.95, True))
    assert out["action"] == "approval"
    ref = out["ref"]
    assert not press(c, ref, "U1")["ok"]  # the requester cannot approve
    assert "waiting" in press(c, ref, "U2")["text"]
    assert press(c, ref, "U3")["ok"]
    assert any(a["action"] == "executed" for a in c.get("/v1/audit").json())


def test_only_the_requester_confirms(monkeypatch):
    from ila.agent.llm import Parse

    c = client()
    out = ask(c, "U1", "can you install zoom", lambda r: Parse("software", "zoom", False, 0.95))
    assert out["action"] == "confirm"
    assert not press(c, out["ref"], "U2")["ok"]
    assert press(c, out["ref"], "U1")["ok"]


def test_reset_for_someone_else_is_refused():
    from ila.agent.llm import Parse

    c = client()
    out = ask(c, "U1", "reset Ben's password", lambda r: Parse("password", None, True, 0.95))
    assert out["action"] == "deny"
