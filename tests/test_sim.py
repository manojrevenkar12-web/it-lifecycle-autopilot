from functools import cache

from ila.lab.run import run_company


@cache
def result():
    return run_company(5)


def test_autopilot_beats_status_quo_on_access_after_leaving():
    d = result()["designs"]
    assert d["autopilot"]["access_hours_after_leave"] < d["status_quo"]["access_hours_after_leave"] / 2
    assert d["autopilot"]["day1_ready"] > d["status_quo"]["day1_ready"]


def test_reconcile_is_what_removes_drift():
    d = result()["designs"]
    assert d["autopilot"]["excess_privileged_days"] < d["no_reconcile"]["excess_privileged_days"] / 3
    assert d["autopilot"]["licence_waste_eur"] < d["no_reconcile"]["licence_waste_eur"]


def test_retries_matter():
    d = result()["designs"]
    assert d["no_retries"]["parked"] > d["autopilot"]["parked"]
    assert d["no_retries"]["day1_ready"] < d["autopilot"]["day1_ready"]


def test_late_hr_records_explain_most_of_what_is_left():
    d = result()["designs"]["autopilot"]
    assert d["after_leave_share_late_hr"] > 0.5
    assert len(d["weekly_open_after_leave"]) == 26
