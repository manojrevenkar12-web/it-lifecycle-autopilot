import contextlib

from ila.engine.runner import Crash, Runner, StepStore, plan
from ila.tenants.fake import ApiError, Tenant


def quiet(name: str = "google", consistency: float = 0.0) -> Tenant:
    return Tenant(name, rate_per_min=10_000, transient=0.0, consistency_s=consistency, seed=1, pools={"M365_E3": 1})


def test_plan_creates_adds_and_removes_extras():
    ops = plan({"enabled": True, "items": {"group:a", "group:old"}}, {"account", "group:a", "group:b"}, remove_extras=True)
    assert ops == [("add", "group:b"), ("remove", "group:old")]
    assert plan(None, {"account", "group:a"}, True) == [("create", "account"), ("add", "group:a")]


def test_plan_for_leaver_returns_licences_then_disables():
    ops = plan({"enabled": True, "items": {"lic:M365_E3", "group:a"}}, None, True)
    assert ops == [("remove", "lic:M365_E3"), ("disable", "account")]
    assert plan({"enabled": False, "items": set()}, None, True) == []


def test_waits_for_directory_sync_then_converges():
    t = quiet(consistency=120)
    out = Runner(StepStore(), [30, 60, 120], 6).converge(t, "a@x", {"account", "group:eng"}, 0, "wf")
    assert out.done and t.accounts["a@x"].items == {"group:eng"}
    assert out.t >= 120


def test_retry_after_is_honoured():
    t = Tenant("slack", rate_per_min=2, transient=0.0, consistency_s=0, seed=1)
    out = Runner(StepStore(), [1], 6).converge(t, "a@x", {"account", "channel:a", "channel:b", "channel:c"}, 0, "wf")
    assert out.done
    assert out.t >= 60  # the third call in the first minute had to wait for the next minute


def test_empty_licence_pool_parks_without_retrying():
    t = quiet("entra")
    t.pools["M365_E3"] = 0
    out = Runner(StepStore(), [1], 6).converge(t, "a@x", {"account", "lic:M365_E3"}, 0, "wf")
    assert not out.done and out.parked is not None and "licence" in out.parked


def test_crash_then_resume_does_not_repeat_steps():
    store = StepStore()
    t = quiet()
    want = {"account", "group:a", "group:b", "group:c"}
    with contextlib.suppress(Crash):
        Runner(store, [1], 6, crash_after_calls=3).converge(t, "a@x", want, 0, "wf")
    before = len(t.log)
    out = Runner(store, [1], 6).converge(t, "a@x", want, 10, "wf")
    assert out.done and t.accounts["a@x"].items == want - {"account"}
    adds = [x for x in t.log if x[2] != "account" and x[3]]
    assert len(adds) == 3 and len(t.log) > before


def test_existing_account_on_create_counts_as_done():
    t = quiet()
    t.seed_account("a@x", set())
    t.accounts["a@x"].enabled = False
    out = Runner(StepStore(), [1], 3).converge(t, "a@x", {"account"}, 0, "wf")
    assert out.done and t.accounts["a@x"].enabled


def test_api_error_retryable_flags():
    assert ApiError(429, "slow down", 5).retryable
    assert ApiError(503, "down").retryable
    assert not ApiError(409, "no licence available").retryable
    assert not ApiError(400, "bad").retryable
