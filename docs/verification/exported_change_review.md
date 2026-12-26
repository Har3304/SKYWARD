# Change review: Checkout API: 4 to 3 replicas

**Reject the cheaper option**

The candidate exceeds the allowance by 5 failure(s). The existing configuration stays within the service target.

- Requests replayed: 10,000
- Success target: 99.9%
- Failure allowance: 10
- Nominal savings: 20%
- Engine outcome: reject
- Audience: internal (owner)

| Measure | Baseline | Candidate | Decision |
|---|---|---|---|
| Cost (USD) | $100.00 | $80.00 | Save $20.00 |
| Failures | 5 | 15 | Over by 5 |
| Success | 99.95% | 99.85% | Below target |
| Budget left | 5 failures | -5 failures | Reject |

## Configuration diff (sandbox only)

| Field | Baseline | Candidate |
|---|---|---|
| name | prod-current | prod-current-candidate |
| replicas | 4 | 3 |
| cost_usd | 100 | 80 |
| failures | 5 | 15 |

## Rollback criteria

- **RB-1** Roll back if failed requests exceed 10 within any 10,000 consecutive requests (the full error budget at 99.9%).
- **RB-2** Roll back if the failure rate over one bucket is more than 2x the budgeted rate (0.1% of requests).
- **RB-3** Roll back if demand exceeds candidate capacity in any bucket (modeled peak 100.6% of capacity).
- **RB-4** Rollback action: restore the baseline configuration shown in the diff. SKYWARD never applies or reverts changes itself.

## Human review

- No human decision recorded.

## Evidence

- [calculated] Failure allowance: 10 requests - floor(requests x (100 - target_pct) / 100) (`rFOcz8fMUHA_qQy0`)
- [calculated / modeled] Baseline cost: 100 USD - sum(quantity x dated unit price) (`GQ0ec4QVVHUHVP7o`)
- [calculated] Baseline success: 99.95 % - (requests - failures) x 100 / requests (`Qz_5kiekhMudAI6u`)
- [calculated / modeled] Candidate cost: 80 USD - sum(quantity x dated unit price) (`hMcsepHryi34eqvX`)
- [calculated / modeled] Candidate failures: 15 requests - capacity replay of recorded demand (`OSG2i0DAl5MTVLiD`)
- [calculated / modeled] Candidate success: 99.85 % - (requests - failures) x 100 / requests (`wP-OwVqdAsNjWWrP`)
- [calculated] Engine outcome: reject - accept iff candidate failures <= allowance and cost is lower; inconclusive if telemetry incomplete (`7Jiak1R_Zzkaxxnc`)
- [calculated] Nominal savings: 20 % - (baseline cost - candidate cost) x 100 / baseline cost (`eP-g1dhy75_kboS6`)
- [observed] Baseline failures: 5 requests - recorded failures of the existing configuration (`OwSRV5qfmS_5BvqC`)
- [observed] Requests replayed: 10000 requests - sum of recorded requests in the window (`JPQN0yFwy-y7QMoE`)

## Notes

- Candidate failures are MODELED: recorded demand replayed against candidate capacity (requests above capacity are assumed to fail; recorded failures carry over).
- Cost is MODELED from the dated price table; it is not a bill.
- Burst check: the recorded peak-minute rate exceeds candidate capacity in 2 bucket(s).

_Simulated change only. SKYWARD did not modify any cloud resource._

Run `yyHqbmpMQ2lCT8JP` / input hash `19a3c53248d68a14`
