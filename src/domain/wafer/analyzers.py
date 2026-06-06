"""Wafer ANALYZERS — the catalog of analyses an agent can call.

Each is a stateless pure function: (records) -> dict. The engine hands in the CURRENT working set
(already narrowed by any filters) and stores the returned dict as a ledger step. This file is the
single place to look for "what analyses exist"; the ANALYZERS list at the bottom is the registry
the domain exposes as tools.

Run this file directly to print the catalog:  python src/domain/wafer/analyzers.py
"""
from __future__ import annotations
from collections import Counter, defaultdict

try:
    from pipeline_engine import Analyzer
except ModuleNotFoundError:                      # allow running this file standalone
    import os, sys
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    from pipeline_engine import Analyzer

BASELINE = 98.0   # reference yield for loss/impact math (only analyzers need it)


def _a_lowest_yield(records):
    agg = defaultdict(list)
    for r in records:
        agg[r["product"]].append(r["yield"])
    stats = sorted(((p, round(sum(v) / len(v), 2)) for p, v in agg.items()), key=lambda x: x[1])
    return {"lowest_product": stats[0][0], "avg_yield": stats[0][1],
            "all_products": [{"product": p, "avg_yield": a} for p, a in stats]}


def _a_pattern_summary(records):
    c = Counter(r["fail_pattern"] for r in records if r["fail_pattern"] != "normal")
    dist = [{"fail_pattern": k, "count": v} for k, v in c.most_common()]
    return {"dominant_pattern": dist[0]["fail_pattern"] if dist else None, "distribution": dist}


def _a_worst_wafer(records):
    w = min(records, key=lambda r: r["yield"])
    return {"product": w["product"], "lot_id": w["lot_id"], "wafer_id": w["wafer_id"],
            "test_time": w["test_time"], "yield": round(w["yield"], 2), "fail_pattern": w["fail_pattern"]}


def _a_tester_breakdown(records):
    c = Counter(r["tester"] for r in records)
    by = [{"tester": k, "count": v} for k, v in c.most_common()]
    total = sum(x["count"] for x in by)
    top = by[0] if by else None
    return {"by_tester": by, "total": total, "concentrated_on": top["tester"] if top else None,
            "concentration_ratio": round(top["count"] / total, 2) if total else 0}


def _a_tester_yield(records):
    agg = defaultdict(list)
    for r in records:
        agg[r["tester"]].append(r["yield"])
    stats = sorted(((t, round(sum(v) / len(v), 2)) for t, v in agg.items()), key=lambda x: x[1])
    return {"lowest_tester": stats[0][0], "avg_yield": stats[0][1],
            "by_tester": [{"tester": t, "avg_yield": a} for t, a in stats]}


def _a_pattern_impact(records):
    agg = defaultdict(list)
    for r in records:
        if r["fail_pattern"] != "normal":
            agg[r["fail_pattern"]].append(r["yield"])
    ranked = [{"fail_pattern": p, "avg_loss": round(BASELINE - sum(ys) / len(ys), 2), "freq": len(ys),
               "total_impact": round((BASELINE - sum(ys) / len(ys)) * len(ys), 1)} for p, ys in agg.items()]
    ranked.sort(key=lambda x: x["total_impact"], reverse=True)
    return {"ranked_by_total_impact": ranked,
            "highest_total_impact": ranked[0]["fail_pattern"] if ranked else None,
            "highest_single_impact": max(ranked, key=lambda x: x["avg_loss"])["fail_pattern"] if ranked else None}


def _a_pattern_distribution(records):
    return {"total": len(records), "by_product": dict(Counter(r["product"] for r in records)),
            "by_tester": dict(Counter(r["tester"] for r in records))}


# ---- registry: the analyses the domain exposes as callable tools ----
ANALYZERS = [
    Analyzer("analyze_lowest_yield", "On the CURRENT working set: product with the lowest average yield.", _a_lowest_yield),
    Analyzer("analyze_pattern_summary", "On the CURRENT working set: dominant fail_pattern (excludes normal).", _a_pattern_summary),
    Analyzer("analyze_worst_wafer", "On the CURRENT working set: the single worst-yield wafer.", _a_worst_wafer),
    Analyzer("analyze_tester_breakdown", "On the CURRENT working set: counts grouped by tester.", _a_tester_breakdown),
    Analyzer("analyze_tester_yield", "On the CURRENT working set: average yield grouped by tester (worst-first).", _a_tester_yield),
    Analyzer("analyze_pattern_impact", "On the CURRENT working set: per-pattern avg_loss x freq = total_impact.", _a_pattern_impact),
    Analyzer("analyze_pattern_distribution", "On the CURRENT working set: spread across product/tester.", _a_pattern_distribution),
]


if __name__ == "__main__":
    print(f"wafer analyzers — {len(ANALYZERS)} callable analyses:\n")
    for a in ANALYZERS:
        print(f"  {a.name:28s} {a.description}")
