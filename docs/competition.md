# Competitive reference points

No hands-on test of either product was done. Everything under "observed" comes from one public vendor page each, read through a web fetch tool that returned stored copies. Vendor documentation beyond these pages was not read, so absence on the page is not absence in the product.

## Public vendor evidence

| | Datadog Bits Investigation | AWS Compute Optimizer |
|---|---|---|
| URL | https://www.datadoghq.com/product/ai/bits-investigation/ | https://aws.amazon.com/compute-optimizer/getting-started/ |
| Copy retrieved | 2026-12-21 (fetched 2026-12-22) | 2026-10-25 (fetched 2026-12-22) |
| Observed on the page | Investigates alerts automatically, explores root causes in parallel, chat about findings, suggested code fixes and actions, role-based access, integrations with Slack, Jira, ServiceNow, GitHub. Vendor claim of faster recovery (a marketing figure, not verified). | Rightsizing recommendations for EC2, Auto Scaling groups, EBS, ECS on Fargate, Lambda, RDS; idle-resource findings; a detail view of how the recommended type would have performed; rules that apply recommendations on a schedule with preview and rollback. |
| Limits stated | Free trial; usage-based credits implied; no preview restriction stated | Up to 24 hours for first recommendations; pricing on another page |
| Not stated on the page | Cost or rightsizing; error-budget replay | Replay against an SLO or error budget; explicit rollback criteria; lookback period; risk scoring |

## Overlap (stated plainly)

- Ranking causes with evidence overlaps Bits Investigation, which does far more of it across real telemetry. SKYWARD's investigator is three fixed hypotheses.
- Proposing smaller configurations and showing how they would have performed overlaps Compute Optimizer's what-if view. Compute Optimizer also applies changes and rolls them back; SKYWARD does neither by design.

## Proposed difference (unproven against the products)

One screen that puts the saving and the error-budget effect of the same change side by side, gives a pass/fail against a stated success target, and exports a review with the boundary and rollback triggers. This is a workflow claim. Whether either product already supports it through features not on these pages is **unverified**.

## Benchmark results

Only against a generic utilization-only rule, on synthetic data: see `docs/benchmark/README.md`. No comparison with either vendor was run, so no superiority claim is made.

## Reproducible comparison test (not run)

1. Take one service with 14 days of request and failure counts at 1-minute resolution and a known SLO.
2. In Compute Optimizer, record the recommended size and its performance-risk information for that service.
3. Export the same telemetry to SKYWARD, set the SLO, replay the recommended size.
4. Record for each: accept or reject, minutes of analyst time to reach a reviewable document, and whether the document states a failure allowance and rollback trigger.
5. If the size is deployed, compare real failures in the following 14 days with the allowance. Success threshold is fixed before step 2.
