"""Every tunable lives in config/. Code reads it here and nowhere else."""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import Any

import yaml

# A source checkout finds config/ next to src/; an installed package (the Docker image) sets ILA_ROOT.
ROOT = Path(os.environ.get("ILA_ROOT") or Path(__file__).resolve().parents[3])
CONFIG = ROOT / "config"


def load_yaml(name: str) -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load((CONFIG / name).read_text())
    return data


@dataclass(frozen=True)
class Settings:
    company: dict[str, Any]
    systems: dict[str, Any]
    engine: dict[str, Any]
    agent: dict[str, Any]


@cache
def settings() -> Settings:
    return Settings(load_yaml("company.yaml"), load_yaml("systems.yaml"), load_yaml("engine.yaml"), load_yaml("agent.yaml"))


def config_hash() -> str:
    h = hashlib.sha256()
    for p in sorted(CONFIG.rglob("*")):
        if p.is_file():
            h.update(str(p.relative_to(CONFIG)).encode())
            h.update(p.read_bytes())
    return h.hexdigest()[:16]
