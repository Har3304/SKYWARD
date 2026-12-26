"""Write import-ready synthetic CSV files:  python scripts/generate_synthetic.py --seed 7 --out fixtures/seed7"""
import argparse
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from skyward import synth  # noqa: E402

a = argparse.ArgumentParser()
a.add_argument("--seed", type=int, default=7)
a.add_argument("--out", default="fixtures/synthetic")
args = a.parse_args()
ex = synth.example(random.Random(args.seed))
out = Path(args.out)
out.mkdir(parents=True, exist_ok=True)
files = synth.to_csv(ex)
window = files.pop("window")
for k, v in files.items():
    (out / f"{k}.csv").write_text(v)
print(f"seed={args.seed} cause={ex['cause']} baseline_replicas={ex['replicas']} window={window[0]}..{window[1]} -> {out}")
