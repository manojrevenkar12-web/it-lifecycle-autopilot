"""Dashboard data: the held-out summary, trimmed to what the UI shows."""

from __future__ import annotations

import json

from ila.core.settings import ROOT


def write_snapshot(split: str = "heldout") -> None:
    r = json.loads((ROOT / "results" / f"{split}.json").read_text())
    out = ROOT / "ui" / "public" / "snapshot.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(r, separators=(",", ":"), default=float))
