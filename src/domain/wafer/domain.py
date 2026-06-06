"""Wafer-yield domain — assembles the domain the engine runs.

Self-contained: this folder holds the loader, filters, role, SOP (sop.yaml), questions
(questions.yaml) and data (data.csv). Analyzers are in analyzers.py (the callable catalog).
All functions are stateless (records in -> records/result out); the engine owns the working set.
To add a domain, copy this folder and rewrite its pieces — engine/agents/schema/db do not change.
"""
from __future__ import annotations
import os

import db
from pipeline_engine import Filter, Domain
from .analyzers import ANALYZERS

HERE = os.path.dirname(os.path.abspath(__file__))
DATA_CSV = os.path.join(HERE, "data.csv")
DB_PATH = os.path.join(HERE, "wafer.db")
SOP_PATH = os.path.join(HERE, "sop.yaml")

ROLE = "wafer-yield analyst"
PRODUCTS = ("P-A", "P-B", "P-C")
TIME_WINDOWS = ("this_week", "this_month", "all")
FAIL_PATTERNS = ("normal", "donut", "edge_ring", "cluster", "random_noise", "scratch", "test_error")

# Time windows (domain data). NOW = fixed experiment baseline; starts match material/verify.py
# (NOW-6d / NOW-29d) so tool outputs line up with the locked answer key.
NOW = "2026-05-30 12:00:00"
WINDOW_START = {
    "this_week": "2026-05-24 12:00:00",
    "this_month": "2026-05-01 12:00:00",
    "all": None,
}

# CSV schema for the generic db loader.
_COLUMNS = [("product", "TEXT"), ("lot_id", "TEXT"), ("wafer_id", "INTEGER"), ("test_house", "TEXT"),
            ("test_time", "TEXT"), ("yield", "REAL"), ("fail_pattern", "TEXT"), ("tester", "TEXT")]
_COERCE = {"wafer_id": int, "yield": float}


def load_records():
    db.build(DATA_CSV, DB_PATH, "wafer_tests", _COLUMNS, _COERCE)
    conn = db.connect(DB_PATH)
    cur = conn.execute('SELECT product, lot_id, wafer_id, test_time, "yield", fail_pattern, tester FROM wafer_tests')
    rows = [{"product": r["product"], "lot_id": r["lot_id"], "wafer_id": r["wafer_id"],
             "test_time": r["test_time"], "yield": r["yield"], "fail_pattern": r["fail_pattern"],
             "tester": r["tester"]} for r in cur.fetchall()]
    conn.close()
    return rows


# ---- filters: (records, **param) -> narrowed records  [stateless] ----
def _f_time(records, time_window):
    if time_window not in TIME_WINDOWS:
        raise ValueError(f"illegal time_window: {time_window!r}")
    start = WINDOW_START.get(time_window)
    return [r for r in records if r["test_time"] >= start] if start else list(records)


def _f_product(records, product):
    if product not in PRODUCTS:
        raise ValueError(f"illegal product: {product!r}")
    return [r for r in records if r["product"] == product]


def _f_pattern(records, fail_pattern):
    if fail_pattern not in FAIL_PATTERNS:
        raise ValueError(f"illegal fail_pattern: {fail_pattern!r}")
    return [r for r in records if r["fail_pattern"] == fail_pattern]


_PROD = {"type": "string", "enum": list(PRODUCTS)}
_TW = {"type": "string", "enum": list(TIME_WINDOWS)}
_PAT = {"type": "string", "enum": list(FAIL_PATTERNS)}

FILTERS = [
    Filter("filter_time", "time_window", "Narrow the working set to a time window. Inherited by later steps.",
           {"time_window": _TW}, ["time_window"], _f_time),
    Filter("filter_product", "product", "Narrow the working set to one product. Inherited by later steps.",
           {"product": _PROD}, ["product"], _f_product),
    Filter("filter_pattern", "fail_pattern", "Narrow the working set to one fail_pattern. Inherited by later steps.",
           {"fail_pattern": _PAT}, ["fail_pattern"], _f_pattern),
]

DOMAIN = Domain(name="wafer", load_records=load_records, filters=FILTERS, analyzers=ANALYZERS,
                sop_path=SOP_PATH, role=ROLE)
