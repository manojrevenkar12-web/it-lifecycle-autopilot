"""Seal the held-out run. `--check` (CI) fails if results or config changed after it."""

from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from ila.core.settings import config_hash  # noqa: E402

RES = ROOT / "results" / "heldout.json"
LOCK = ROOT / "results" / "heldout.lock.json"


def sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


def main() -> None:
    if not RES.exists():
        sys.exit("results/heldout.json is missing")
    results = json.loads(RES.read_text())
    if "--check" in sys.argv:
        if not LOCK.exists():
            sys.exit("results/heldout.lock.json is missing")
        lock = json.loads(LOCK.read_text())
        problems = []
        if lock["results_sha256"] != sha(RES):
            problems.append("results/heldout.json changed after it was locked")
        if lock["config_hash"] != results["config_hash"]:
            problems.append("lock and results disagree on the config hash")
        if config_hash() != lock["config_hash"]:
            problems.append("config/ changed after the held-out run")
        if problems:
            sys.exit("\n".join(problems))
        print(f"held-out lock ok (seeds {results['seeds']}, config {lock['config_hash']})")
        return
    if LOCK.exists():
        sys.exit("already locked")
    LOCK.write_text(
        json.dumps({"seeds": results["seeds"], "config_hash": results["config_hash"], "results_sha256": sha(RES)}, indent=2) + "\n"
    )
    print("locked")


if __name__ == "__main__":
    main()
