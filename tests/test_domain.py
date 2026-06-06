"""Lock the ACTIVE pipeline analyzers (wafer_domain via the engine) to the objective answer key
(material/answer_key.md, computed by material/verify.py on seed=42 data).

Each check drives the real engine.Pipeline + wafer domain — the same code the agents use. If any
fail, the experiment's ground truth has drifted. Run:  python tests/test_domain.py
"""
from __future__ import annotations
import sys, os
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8")
    except Exception:
        pass
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

import pipeline_engine as engine  # noqa: E402
import domain                    # noqa: E402

DOM = domain.load("wafer")
failures = []


def P():
    return engine.Pipeline(DOM)


def check(name, got, want):
    ok = got == want
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}")
    if not ok:
        print(f"        got : {got}\n        want: {want}")
        failures.append(name)


print("=== Qa  filter_time(this_week) -> analyze_lowest_yield ===")
p = P(); p.call("filter_time", time_window="this_week"); a = p.call("analyze_lowest_yield")
check("lowest_product", a["lowest_product"], "P-C")
check("avg_yield", a["avg_yield"], 93.26)

print("=== Qb  filter_product(P-B)+filter_time(this_month) -> analyze_pattern_summary ===")
p = P(); p.call("filter_product", product="P-B"); p.call("filter_time", time_window="this_month")
b = p.call("analyze_pattern_summary")
check("dominant_pattern", b["dominant_pattern"], "edge_ring")
check("edge_ring count", b["distribution"][0], {"fail_pattern": "edge_ring", "count": 29})

print("=== Qc  filter_product(P-C) -> analyze_worst_wafer ===")
p = P(); p.call("filter_product", product="P-C"); c = p.call("analyze_worst_wafer")
check("lot_id", c["lot_id"], "P-C-LOT02")
check("wafer_id", c["wafer_id"], 5)
check("yield", c["yield"], 83.35)
check("fail_pattern", c["fail_pattern"], "donut")
check("test_time date", c["test_time"][:10], "2026-05-24")

print("=== Qd  analyze_pattern_impact (all data) ===")
d = P().call("analyze_pattern_impact")
check("highest_total_impact", d["highest_total_impact"], "edge_ring")
check("highest_single_impact", d["highest_single_impact"], "donut")
top = {x["fail_pattern"]: x for x in d["ranked_by_total_impact"]}
check("edge_ring impact", (top["edge_ring"]["avg_loss"], top["edge_ring"]["freq"], top["edge_ring"]["total_impact"]),
      (8.67, 53, 459.7))
check("donut total_impact", top["donut"]["total_impact"], 444.7)

print("=== Qe  filter_pattern(test_error) -> analyze_tester_breakdown ===")
p = P(); p.call("filter_pattern", fail_pattern="test_error"); e = p.call("analyze_tester_breakdown")
check("total", e["total"], 11)
check("concentrated_on", e["concentrated_on"], "TESTER_3")
check("concentration_ratio", e["concentration_ratio"], 0.82)
check("TESTER_3 count", e["by_tester"][0], {"tester": "TESTER_3", "count": 9})

print("=== tester_yield  filter_time(this_week) -> analyze_tester_yield ===")
p = P(); p.call("filter_time", time_window="this_week"); ty = p.call("analyze_tester_yield")
check("lowest_tester", ty["lowest_tester"], "TESTER_2")
check("lowest avg_yield", ty["avg_yield"], 94.58)
check("by_tester ranked", ty["by_tester"], [{"tester": "TESTER_2", "avg_yield": 94.58},
      {"tester": "TESTER_3", "avg_yield": 94.94}, {"tester": "TESTER_1", "avg_yield": 95.94}])

print("=== Qf  filter_pattern(random_noise) -> analyze_pattern_distribution ===")
p = P(); p.call("filter_pattern", fail_pattern="random_noise"); f = p.call("analyze_pattern_distribution")
check("total", f["total"], 19)
check("by_product", f["by_product"], {"P-A": 12, "P-B": 4, "P-C": 3})
check("by_tester", f["by_tester"], {"TESTER_2": 10, "TESTER_1": 5, "TESTER_3": 4})

print("=== data-inheritance: this_week ∩ P-C dominant = donut (the compound trap) ===")
p = P(); p.call("filter_time", time_window="this_week"); p.call("filter_product", product="P-C")
check("scoped dominant", p.call("analyze_pattern_summary")["dominant_pattern"], "donut")
p = P(); p.call("filter_time", time_window="this_week")
check("unscoped dominant (dropped product)", p.call("analyze_pattern_summary")["dominant_pattern"], "edge_ring")

print("=== typed-param guards ===")
for bad in [("filter_product", {"product": "P-Z"}), ("filter_time", {"time_window": "yesterday"}),
            ("filter_pattern", {"fail_pattern": "meltdown"})]:
    name, args = bad
    try:
        P().call(name, **args)
        check(f"{name} rejects {args}", "no error", "ValueError")
    except ValueError:
        check(f"{name} rejects {args}", "ValueError", "ValueError")

print("\n" + "=" * 56)
if failures:
    print(f"DOMAIN LOCK: FAIL  ({len(failures)}) -> {failures}")
    sys.exit(1)
print("DOMAIN LOCK: PASS  -- active analyzers match the answer key.")
