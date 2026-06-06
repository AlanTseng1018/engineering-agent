"""Domain registry — one self-contained folder per domain.

`ls src/domain/` shows the available domains. Each subfolder is a package exposing `DOMAIN`
(a pipeline_engine.Domain) plus its own sop.yaml / questions.yaml / data.csv. To add a domain,
copy the wafer/ folder and rewrite its pieces — nothing in the engine, agents, schema or db changes.
"""
from __future__ import annotations
import os
import importlib

import config

DIR = os.path.dirname(os.path.abspath(__file__))


def available() -> list:
    """Names of the domains present under src/domain/ (each has a DOMAIN)."""
    return sorted(d for d in os.listdir(DIR)
                  if os.path.isdir(os.path.join(DIR, d)) and not d.startswith(("_", ".")))


def active() -> str:
    """The active domain name from the top-level config.yaml (falls back to 'wafer')."""
    return config.get("domain")


def load(name: str):
    """Return the Domain object for `name` (imports domain.<name>)."""
    if name not in available():
        raise ValueError(f"unknown domain {name!r}; available: {available()}")
    return importlib.import_module(f"domain.{name}").DOMAIN


def questions_path(name: str) -> str:
    """Path to a domain's questions.yaml (experiment inputs live with the domain)."""
    return os.path.join(DIR, name, "questions.yaml")
