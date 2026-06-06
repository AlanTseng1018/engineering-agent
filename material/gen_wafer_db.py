"""
Wafer yield mock database generator.
Generates a single table that embeds deterministic answers for 7 evaluation questions.
"""
import numpy as np
import pandas as pd
from datetime import datetime, timedelta

rng = np.random.default_rng(42)  # fixed seed -> reproducible data

# ---- config ----
BASELINE = 98.0
PRODUCTS = ["P-A", "P-B", "P-C"]
TESTERS = ["TESTER_1", "TESTER_2", "TESTER_3"]
LOTS_PER_PRODUCT = 5
WAFERS_PER_LOT = 25

# yield impact ranges (low, high) in % — loss subtracted from baseline
IMPACT = {
    "normal":       (0.0, 0.5),
    "donut":        (9.0, 15.0),
    "edge_ring":    (7.0, 10.0),
    "cluster":      (2.0, 6.0),
    "random_noise": (0.5, 2.0),
    "scratch":      (0.5, 2.0),
    "test_error":   (0.5, 2.0),
}

# per-product pattern composition (must sum to 1.0)
COMPOSITION = {
    "P-A": {"normal":0.50,"donut":0.02,"edge_ring":0.05,"cluster":0.10,"random_noise":0.13,"scratch":0.15,"test_error":0.05},
    "P-B": {"normal":0.50,"donut":0.03,"edge_ring":0.30,"cluster":0.07,"random_noise":0.04,"scratch":0.03,"test_error":0.03},
    "P-C": {"normal":0.50,"donut":0.20,"edge_ring":0.18,"cluster":0.05,"random_noise":0.03,"scratch":0.02,"test_error":0.02},
}

NOW = datetime(2026, 5, 30, 12, 0, 0)
MONTH_START = NOW - timedelta(days=29)   # this month window
WEEK_START = NOW - timedelta(days=6)      # this week window

rows = []
for product in PRODUCTS:
    comp = COMPOSITION[product]
    patterns = list(comp.keys())
    probs = np.array([comp[p] for p in patterns])
    probs = probs / probs.sum()
    for lot_idx in range(1, LOTS_PER_PRODUCT + 1):
        lot_id = f"{product}-LOT{lot_idx:02d}"
        # CONTROLLED time placement so every product has equal samples in "this week".
        # Lots 1-2 -> this week (recent 6 days); lots 3-5 -> earlier this month.
        if lot_idx <= 2:
            lot_day = WEEK_START + timedelta(days=int(rng.integers(0, 6)))
        else:
            lot_day = MONTH_START + timedelta(days=int(rng.integers(0, 20)))
        for wafer_id in range(1, WAFERS_PER_LOT + 1):
            pat = rng.choice(patterns, p=probs)
            lo, hi = IMPACT[pat]
            loss = rng.uniform(lo, hi)
            noise = rng.uniform(-0.3, 0.3)  # small normal random fluctuation
            yld = round(BASELINE - loss + noise, 2)

            # tester assignment
            if pat == "test_error":
                # 80% concentrated on TESTER_3, 20% random
                tester = "TESTER_3" if rng.random() < 0.80 else rng.choice(TESTERS)
            else:
                tester = rng.choice(TESTERS)  # others: random, no correlation

            # time: each wafer near its lot day, some lots land in "this week"
            test_time = lot_day + timedelta(hours=int(rng.integers(0, 72)))

            rows.append({
                "product": product,
                "lot_id": lot_id,
                "wafer_id": wafer_id,
                "test_house": "FAB_TEST_A",
                "test_time": test_time,
                "yield": yld,
                "fail_pattern": pat,
                "tester": tester,
            })

df = pd.DataFrame(rows)
df = df.sort_values("test_time").reset_index(drop=True)
df.to_csv("/home/claude/wafer_db.csv", index=False)
print(f"Generated {len(df)} wafers -> wafer_db.csv")
print(df.head(3).to_string())
