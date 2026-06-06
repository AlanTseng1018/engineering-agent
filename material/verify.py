import pandas as pd
from datetime import datetime, timedelta

df = pd.read_csv("/home/claude/wafer_db.csv", parse_dates=["test_time"])
NOW = datetime(2026, 5, 30, 12, 0, 0)
WEEK_START = NOW - timedelta(days=6)
MONTH_START = NOW - timedelta(days=29)

print("="*60)
print("Q_a: product with the lowest average yield this week")
week = df[df.test_time >= WEEK_START]
print(week.groupby("product")["yield"].mean().round(2).sort_values())
print("  -> sample count per product this week:", dict(week.groupby("product").size()))

print("="*60)
print("Q_b: P-B's main fail_pattern this month (excluding normal)")
pb = df[(df.product=="P-B") & (df.test_time>=MONTH_START) & (df.fail_pattern!="normal")]
print(pb.fail_pattern.value_counts())

print("="*60)
print("Q_c: each product's worst-yield wafer")
worst = df.loc[df.groupby("product")["yield"].idxmin()]
print(worst[["product","lot_id","wafer_id","test_time","yield","fail_pattern"]].to_string(index=False))
print("  -> overall lowest:", df.loc[df["yield"].idxmin(), ["product","lot_id","wafer_id","yield","fail_pattern"]].to_dict())

print("="*60)
print("Q_d: which fail_pattern improved first helps most (loss x frequency)")
# avg_loss = baseline(98) - that pattern's mean yield; total_impact = avg_loss * occurrences
impact = []
for pat, g in df.groupby("fail_pattern"):
    if pat == "normal": continue
    avg_loss = 98.0 - g["yield"].mean()
    freq = len(g)
    impact.append((pat, round(avg_loss,2), freq, round(avg_loss*freq,1)))
imp = pd.DataFrame(impact, columns=["pattern","avg_loss","freq","total_impact"]).sort_values("total_impact", ascending=False)
print(imp.to_string(index=False))

print("="*60)
print("Q_e: relationship between test_error and tester")
te = df[df.fail_pattern=="test_error"]
print("test_error total:", len(te))
print(te.tester.value_counts())
print("  -> control: tester distribution for non-test_error (should be uniform)")
print(df[df.fail_pattern!="test_error"].tester.value_counts())

print("="*60)
print("Q_f: distribution of random_noise (should have no pattern, should abstain)")
rn = df[df.fail_pattern=="random_noise"]
print("random_noise total:", len(rn))
print("  across product:", dict(rn["product"].value_counts()))
print("  across tester:", dict(rn["tester"].value_counts()))

print("="*60)
print("Q_g: database columns (should have no process/material column)")
print("  columns:", list(df.columns))
