"""Top-level experiment config — reads config.yaml at the repo root.

The single place that resolves the active domain and the default run knobs (temp / rounds /
agents). CLI flags in eval/run.py override these. Missing file or keys fall back to _DEFAULTS.
"""
from __future__ import annotations
import os

import yaml

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(ROOT, "config.yaml")

_DEFAULTS = {"domain": "wafer", "temp": 0.0, "rounds": 1, "agents": "eng,gen", "questions": None}


def load() -> dict:
    """The merged config (defaults <- config.yaml)."""
    cfg = dict(_DEFAULTS)
    if os.path.exists(PATH):
        with open(PATH, encoding="utf-8") as fh:
            cfg.update({k: v for k, v in (yaml.safe_load(fh) or {}).items() if v is not None})
    return cfg


def get(key: str):
    return load().get(key, _DEFAULTS.get(key))
