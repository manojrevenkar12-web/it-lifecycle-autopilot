"""Seeded randomness keyed by strings, so a result never depends on call order elsewhere."""

from __future__ import annotations

import hashlib

import numpy as np


def key(*parts: object) -> int:
    h = hashlib.blake2b(":".join(map(str, parts)).encode(), digest_size=8)
    return int.from_bytes(h.digest(), "big")


def rng(*parts: object) -> np.random.Generator:
    """A numpy generator for one named purpose, e.g. rng(seed, "demand", client)."""
    return np.random.default_rng(key(*parts))
