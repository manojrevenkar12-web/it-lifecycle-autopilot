"""Command line: `ila dev`, `ila heldout`, `ila report`, `ila snapshot`, `ila company`, `ila serve`."""

from __future__ import annotations

import argparse
import json
import sys

from ila.core.settings import ROOT


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(prog="ila", description="IT lifecycle autopilot")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("dev", help="run the dev seeds (for tuning)")
    h = sub.add_parser("heldout", help="run the held-out seeds once")
    h.add_argument("--force", action="store_true", help="rebuild a lost results file even though the run is locked")
    sub.add_parser("report", help="write held-out results into README.md")
    sub.add_parser("snapshot", help="write ui/public/snapshot.json from held-out results")
    c = sub.add_parser("company", help="print the simulated company for a seed")
    c.add_argument("--seed", type=int, default=1)
    s = sub.add_parser("serve", help="run the API")
    s.add_argument("--port", type=int, default=8890)
    a = p.parse_args(argv)

    if a.cmd == "dev":
        from ila.lab.experiments import run_split

        out = run_split("dev")
        print(
            json.dumps(
                {
                    x["design"]: {
                        k: round(x[k], 2) for k in ("day1_ready", "access_hours_after_leave", "licence_waste_eur", "it_hours_per_week")
                    }
                    for x in out["lifecycle"]
                },
                indent=1,
            )
        )
    elif a.cmd == "heldout":
        if (ROOT / "results" / "heldout.lock.json").exists() and not a.force:
            sys.exit("held-out run is locked; it runs once (use --force only to rebuild a lost file)")
        from ila.lab.experiments import run_split

        run_split("heldout")
        print("results/heldout.json written; run `python scripts/lock.py` once to seal it", file=sys.stderr)
    elif a.cmd == "report":
        from ila.lab.report import write_readme

        write_readme(json.loads((ROOT / "results" / "heldout.json").read_text()))
    elif a.cmd == "snapshot":
        from ila.lab.snapshot import write_snapshot

        write_snapshot()
    elif a.cmd == "company":
        from ila.world.company import build, summary

        print(json.dumps(summary(build(a.seed)), indent=1))
    elif a.cmd == "serve":
        import uvicorn

        from ila.api.app import create_app

        uvicorn.run(create_app(), host="0.0.0.0", port=a.port)


if __name__ == "__main__":
    main()
