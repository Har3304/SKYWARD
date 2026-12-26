# Buyer pilot plan (proposal, not agreed with anyone)

**Question.** For changes a platform team was going to review anyway, does SKYWARD's verdict match what happened, and is the review document usable as is?

**Scope.** 4 weeks, one team, 5 to 10 services with request and failure counts per minute and a written success target. Read-only exports.

**Agree before starting**
- Primary threshold: of rightsizing changes actually deployed during the pilot, SKYWARD's accept/reject agrees with the observed 14-day outcome (failures within or over the allowance) in at least 8 of 10. Fewer than 10 deployed changes means the pilot is inconclusive.
- Safety threshold: zero changes that SKYWARD accepted and that then exceeded the allowance.
- Usability threshold: reviewers accept the exported review without rewriting it in at least 7 of 10 reviews.

**Not measured:** money saved. Savings shown are modeled from a price table.

**Needed for a pilot and missing today:** SSO or expiring tokens, an importer for the team's actual export format, PostgreSQL verification, a live-model test if assisted mode is wanted.
