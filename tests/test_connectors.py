import json

import httpx

from ila.agent.llm import AnthropicModel
from ila.agent.requests import Request
from ila.engine.runner import Runner, StepStore
from ila.tenants.connectors import GoogleDirectoryConnector, GraphConnector, JamfConnector, SlackConnector

IDS = {"group:eng": "g-eng", "lic:ENTRA_P1": "sku-p1"}


def graph_mock(calls, fail_first_add=False):
    state = {"user": None, "groups": set(), "skus": set(), "throttled": not fail_first_add}

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append((req.method, req.url.path))
        path = req.url.path
        if req.method == "GET" and path.endswith("/memberOf"):
            return httpx.Response(200, json={"value": [{"id": g} for g in state["groups"]]})
        if req.method == "GET" and path.startswith("/v1.0/users/"):
            if state["user"] is None:
                return httpx.Response(404, json={"error": {"code": "Request_ResourceNotFound"}})
            return httpx.Response(200, json=state["user"] | {"assignedLicenses": [{"skuId": s} for s in state["skus"]]})
        if req.method == "POST" and path == "/v1.0/users":
            body = json.loads(req.content)
            assert body["passwordProfile"]["forceChangePasswordNextSignIn"]
            state["user"] = {"id": "u1", "accountEnabled": body["accountEnabled"]}
            return httpx.Response(201, json=state["user"])
        if req.method == "POST" and path.endswith("/members/$ref"):
            if not state["throttled"]:
                state["throttled"] = True
                return httpx.Response(429, headers={"Retry-After": "7"})
            assert json.loads(req.content)["@odata.id"].endswith("/directoryObjects/u1")
            state["groups"].add(path.split("/")[3])
            return httpx.Response(204)
        if path.endswith("/assignLicense"):
            body = json.loads(req.content)
            state["skus"] |= {x["skuId"] for x in body["addLicenses"]}
            state["skus"] -= set(body["removeLicenses"])
            return httpx.Response(200, json={})
        if req.method == "PATCH":
            state["user"]["accountEnabled"] = json.loads(req.content)["accountEnabled"]
            return httpx.Response(200)
        if path.endswith("/revokeSignInSessions"):
            return httpx.Response(200, json={"value": True})
        return httpx.Response(500)

    return handler, state


def test_graph_joiner_then_leaver_through_the_runner():
    calls: list = []
    handler, state = graph_mock(calls, fail_first_add=True)
    waits: list = []
    g = GraphConnector(httpx.Client(transport=httpx.MockTransport(handler), base_url="https://graph.microsoft.com"), lambda: "tok", IDS)
    r = Runner(StepStore(), [1], 4, sleep=waits.append)
    out = r.converge(g, "ann@x.example", {"account", "group:eng", "lic:ENTRA_P1"}, 0, "join")
    assert out.done and state["groups"] == {"g-eng"} and state["skus"] == {"sku-p1"}
    assert waits == [7.0]  # Retry-After from the 429
    out = r.converge(g, "ann@x.example", None, 0, "leave")
    assert out.done and state["user"]["accountEnabled"] is False and state["skus"] == set()
    assert ("POST", "/v1.0/users/ann@x.example/revokeSignInSessions") in calls


def test_graph_licence_conflict_is_not_retried():
    def handler(req):
        if req.url.path.endswith("/assignLicense"):
            return httpx.Response(409, text="License quota exceeded")
        return httpx.Response(200, json={"id": "u1", "accountEnabled": True, "assignedLicenses": [], "value": []})

    g = GraphConnector(httpx.Client(transport=httpx.MockTransport(handler), base_url="https://g"), lambda: "t", {"lic:M365_E3": "s"})
    out = Runner(StepStore(), [1], 4, sleep=lambda s: None).converge(g, "a@x", {"account", "lic:M365_E3"}, 0, "wf")
    assert not out.done and "licence" in (out.parked or "")


def test_google_suspends_and_manages_groups():
    seen = []

    def handler(req):
        seen.append((req.method, req.url.path, req.content))
        if req.method == "GET" and req.url.path.endswith("/users/a@x"):
            return httpx.Response(200, json={"primaryEmail": "a@x", "suspended": False})
        if req.url.path.endswith("/groups"):
            return httpx.Response(200, json={"groups": [{"email": "eng@x"}]})
        return httpx.Response(200, json={})

    c = GoogleDirectoryConnector(
        httpx.Client(transport=httpx.MockTransport(handler), base_url="https://admin.googleapis.com"),
        lambda: "t",
        {"group:eng": "eng@x", "group:all": "all@x"},
    )
    assert c.get("a@x") == {"enabled": True, "items": {"group:eng"}}
    c.add("a@x", "group:all")
    c.set_enabled("a@x", False)
    assert ("PUT", "/admin/directory/v1/users/a@x", b'{"suspended":true}') in seen
    assert any(m == "POST" and p == "/admin/directory/v1/groups/all@x/members" for m, p, _ in seen)


def test_slack_scim_deactivates_and_maps_ratelimit():
    seen = []

    def handler(req):
        seen.append((req.method, req.url.path, req.content))
        if req.url.path == "/scim/v2/Users":
            return httpx.Response(
                200, json={"totalResults": 1, "Resources": [{"id": "U1", "userName": "a@x", "active": True, "groups": []}]}
            )
        if req.url.path == "/api/conversations.invite":
            return httpx.Response(200, json={"ok": False, "error": "ratelimited"})
        return httpx.Response(200, json={"ok": True})

    c = SlackConnector(
        httpx.Client(transport=httpx.MockTransport(handler), base_url="https://api.slack.com"), lambda: "t", {"channel:eng": "C1"}
    )
    c.set_enabled("a@x", False)
    patch = json.loads(seen[-1][2])
    assert seen[-1][1] == "/scim/v2/Users/U1" and patch["Operations"][0] == {"op": "replace", "path": "active", "value": False}
    try:
        c.add("a@x", "channel:eng")
        raise AssertionError("expected an ApiError")
    except Exception as e:
        assert getattr(e, "status", None) == 429


def test_jamf_locks_a_leavers_mac():
    seen = []

    def handler(req):
        seen.append((req.method, req.url.path, req.content))
        if req.url.path == "/api/v1/computers-inventory":
            return httpx.Response(200, json={"results": [{"general": {"managementId": "m-1"}}]})
        return httpx.Response(201, json={})

    c = JamfConnector(httpx.Client(transport=httpx.MockTransport(handler), base_url="https://x.jamfcloud.com"), lambda: "t")
    assert c.get("a@x") == {"enabled": True, "items": {"device:mac"}}
    c.set_enabled("a@x", False)
    cmd = json.loads(seen[-1][2])
    assert seen[-1][1] == "/api/v2/mdm/commands" and cmd["commandData"]["commandType"] == "DEVICE_LOCK"


def req(text):
    return Request(1, 0, "a@x", "sales", "other", None, "en", text)


def test_anthropic_model_forces_a_tool_call_and_reads_it():
    sent = {}

    def handler(r):
        sent.update(json.loads(r.content))
        return httpx.Response(
            200,
            json={
                "content": [
                    {
                        "type": "tool_use",
                        "name": "record_request",
                        "input": {"intent": "software", "entity": "zoom", "for_other": False, "confidence": 0.9, "asks_privileged": False},
                    }
                ]
            },
        )

    m = AnthropicModel(httpx.Client(transport=httpx.MockTransport(handler), base_url="https://api.anthropic.com"), "m", "k")
    out = m.parse(req("Can you install zoom?"))
    assert (out.intent, out.entity, out.confidence) == ("software", "zoom", 0.9)
    assert sent["tool_choice"] == {"type": "tool", "name": "record_request"}
    assert "<message>" in sent["messages"][0]["content"]


def test_anthropic_model_errors_become_low_confidence():
    m = AnthropicModel(httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(529)), base_url="https://a"), "m", "k")
    assert m.parse(req("hi")).confidence == 0.0
    bad = lambda r: httpx.Response(200, json={"content": [{"type": "tool_use", "input": {"intent": "hack"}}]})  # noqa: E731
    m = AnthropicModel(httpx.Client(transport=httpx.MockTransport(bad), base_url="https://a"), "m", "k")
    assert m.parse(req("hi")).confidence == 0.0
