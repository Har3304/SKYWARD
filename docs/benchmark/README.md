# Benchmark report

Command: `python scripts/benchmark.py --seed 20261221 --n 300` · output `results.json`, `raw_pairs.json`, `raw_hypotheses.json`. Synthetic data only. No live calls, no replayed model responses.

**Setup.** Each example is one service-day simulated per minute (diurnal load, a burst, and one of three injected causes). Both methods receive the same hourly export. Every replica count below the baseline is a candidate proposal. Truth: per-minute overflow plus background failures, compared with the 99.9% allowance.

| Metric (unit) | SKYWARD replay, shipped | Utilization-only (p95 hourly ≤ 80%) | Hourly replay only (first version) |
|---|---|---|---|
| Unsafe proposals rejected (proposals) | 1,911 / 1,911 | 1,866 / 1,911 | 1,753 / 1,911 |
| Safe proposals accepted (proposals) | 440 / 598 | 348 / 598 | 598 / 598 |
| Cheapest accepted option truly unsafe (examples) | 0 / 300 | 28 / 300 | 122 / 300 |
| Mean modeled saving where the pick was safe (% of baseline cost) | 20.20, n=192 | 16.14, n=188 | 23.57, n=143 |
| Top-1 cause correct (examples) | 76 / 90 | 27 / 90 (always "capacity") | same investigator |
| Investigator compute time (ms, machine time) | median 1.5, max 2.7, n=90 | not measured | |

**Regression found and kept on record.** The first engine version replayed hourly totals only and rejected fewer unsafe proposals than the baseline (`results_before_peak_guard.json`). The fix adds a check of the recorded peak-minute rate against per-minute capacity (`engine/telemetry.peak_exceedances`), with a regression test.

**What this does and does not support.**
- It supports: on this generator, the shipped rule rejects unsafe downsizing the baseline lets through, while accepting more of the safe ones.
- It does not support any field claim. The generator's failure mechanism (requests above per-minute capacity fail) is the same one the guard checks, so a perfect score is expected. Real systems queue, shed, retry and degrade.
- The shipped rule is conservative: 158 of 598 safe proposals are rejected.
- Hypothesis accuracy depends on three injected causes matching the investigator's three hypotheses; 14 of 90 are still wrong.
- "Investigation time" is function runtime. Analyst time was not measured.
- Inconclusive: whether any of this holds without `peak_rpm` in the export. Without it the guard cannot run and the product says so in the notes.
