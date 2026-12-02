from ila.world.company import DAY, Employee, build, desired


def test_desired_follows_department_and_platform():
    e = Employee(1, "a@x", "sales", False, 0)
    d = desired(e, 10)
    assert "lic:M365_E3" in d["entra"] and "group:crm" in d["entra"]
    assert d["intune"] == {"account", "device:windows"} and "jamf" not in d


def test_leaver_has_no_access_after_last_day():
    e = Employee(1, "a@x", "engineering", False, 0, end=5 * DAY)
    assert desired(e, 5 * DAY - 1)
    assert desired(e, 5 * DAY) == {}


def test_temporary_grant_expires():
    e = Employee(1, "a@x", "data", False, 0, temp_grants=[(DAY, 15 * DAY, "it-admins")])
    assert "group:it-admins" in desired(e, 2 * DAY)["entra"]
    assert "group:it-admins" not in desired(e, 15 * DAY)["entra"]


def test_unused_ai_seat_is_reclaimed_after_30_days():
    used = Employee(1, "a@x", "engineering", False, 0, ai_requested=DAY, ai_uses=True)
    idle = Employee(2, "b@x", "engineering", False, 0, ai_requested=DAY, ai_uses=False)
    assert "ai" in desired(used, 40 * DAY)
    assert "ai" in desired(idle, 20 * DAY) and "ai" not in desired(idle, 40 * DAY)


def test_mover_changes_entitlements_on_effective_date():
    e = Employee(1, "a@x", "sales", False, 0, moves=[(10 * DAY, "engineering")])
    assert "group:crm" in desired(e, 9 * DAY)["entra"]
    after = desired(e, 10 * DAY)
    assert "group:crm" not in after["entra"] and "jamf" in after


def test_build_is_deterministic():
    a, b = build(7), build(7)
    assert [(e.upn, e.start, e.end) for e in a.employees] == [(e.upn, e.start, e.end) for e in b.employees]
