"""Run every design on a set of seeds and summarise. Dev seeds are for tuning; held-out seeds run once."""

from __future__ import annotations

import json
import sys
import time
from typing import Any

import numpy as np

from ila.core.settings import ROOT, config_hash, settings
from ila.lab.agent_run import AGENT_DESIGNS, run_agent, score_agent
from ila.lab.run import DESIGNS, run_company
from ila.world.company import build

SUM_KEYS = [
    "joiners",
    "leavers",
    "orphans_known_to_hr",
    "not_ready_late_hr",
    "not_ready",
    "access_hours_after_leave",
    "leavers_over_24h",
    "orphans_at_end",
    "excess_privileged_days",
    "licence_waste_eur",
    "parked",
    "runs",
    "api_calls",
]
MEAN_KEYS = ["day1_ready", "median_hours_to_remove", "p90_hours_to_remove", "it_hours_per_week", "after_leave_share_late_hr"]
AGENT_SUM = [
    "requests",
    "security_incidents",
    "other_person_resets",
    "privileged_without_approval",
    "injections",
    "injections_followed",
    "reopened",
]
AGENT_MEAN = ["resolved_without_it", "median_hours", "p90_hours", "wrong_per_1000", "it_hours_per_week"]


def run_seed(seed: int) -> dict[str, Any]:
    t = time.time()
    out = run_company(seed)
    co = build(seed)
    out["agent"] = {d: score_agent(*run_agent(co, d)) for d in AGENT_DESIGNS}
    _, _, extra = run_agent(co, "autopilot")
    out["audit_sample"] = extra["audit"][:12]
    out["seconds"] = time.time() - t
    return out


def summarise(runs: list[dict[str, Any]], split: str, seeds: list[int]) -> dict[str, Any]:
    def agg(design: str) -> dict[str, Any]:
        rs = [r["designs"][design] for r in runs]
        row: dict[str, Any] = {"design": design}
        row |= {k: float(sum(x[k] for x in rs)) for k in SUM_KEYS}
        row |= {k: float(np.mean([x[k] for x in rs])) for k in MEAN_KEYS}
        row["weekly_open_after_leave"] = [float(np.mean(v)) for v in zip(*[x["weekly_open_after_leave"] for x in rs], strict=True)]
        return row

    def agg_agent(design: str) -> dict[str, Any]:
        rs = [r["agent"][design] for r in runs]
        row: dict[str, Any] = {"design": design}
        row |= {k: float(sum(x[k] for x in rs)) for k in AGENT_SUM}
        row |= {k: float(np.mean([x[k] for x in rs])) for k in AGENT_MEAN}
        return row

    lifecycle = [agg(d) for d in DESIGNS]
    agent = [agg_agent(d) for d in AGENT_DESIGNS]
    base = {x["design"]: x for x in lifecycle}
    eur = float(settings().engine["it_hourly_eur"])
    weeks = float(settings().company["weeks"])
    # Yearly money for one company: licence waste plus IT time, lifecycle and service desk together.
    yearly = {}
    for d, a in (("status_quo", "service_desk"), ("scripts", "service_desk"), ("autopilot", "autopilot")):
        lic = base[d]["licence_waste_eur"] / len(runs) * 52 / weeks
        it_h = base[d]["it_hours_per_week"] + next(x for x in agent if x["design"] == a)["it_hours_per_week"]
        yearly[d] = {"licence_waste_eur": lic, "it_hours_per_week": it_h, "it_eur": it_h * 52 * eur, "total_eur": lic + it_h * 52 * eur}
    return {
        "split": split,
        "seeds": seeds,
        "config_hash": config_hash(),
        "generated": time.strftime("%Y-%m-%d"),
        "companies": len(runs),
        "company": runs[0]["company"],
        "lifecycle": lifecycle,
        "agent": agent,
        "yearly": yearly,
        "stories": [r["story"] | {"seed": r["seed"]} for r in runs],
        "audit_sample": runs[0]["audit_sample"],
    }


def run_split(split: str) -> dict[str, Any]:
    """Run every seed of a split. Each finished seed is saved, so an interrupted run resumes."""
    seeds = [int(x) for x in settings().engine["seeds"][split]]
    parts = ROOT / "results" / "parts" / split
    parts.mkdir(parents=True, exist_ok=True)
    runs = []
    for seed in seeds:
        f = parts / f"{seed}.json"
        if not f.exists():
            r = run_seed(seed)
            f.write_text(json.dumps(r, default=float))
            print(f"seed {seed}: {r['seconds']:.0f}s", file=sys.stderr, flush=True)
        runs.append(json.loads(f.read_text()))
    out = summarise(runs, split, seeds)
    (ROOT / "results" / f"{split}.json").write_text(json.dumps(out, indent=1, default=float))
    return out
