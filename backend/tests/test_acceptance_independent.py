"""Independent acceptance tests. Expected values come ONLY from spec/ACCEPTANCE_CASE.json,
which the application never reads (tests/test_runtime_isolation.py enforces that)."""
import json
from decimal import Decimal
from pathlib import Path

import pytest

from skyward.engine import budget

CASE = json.loads((Path(__file__).resolve().parents[2] / "spec" / "ACCEPTANCE_CASE.json").read_text())
I, E = CASE["inputs"], CASE["expected"]


def run(cf=None, tc=True):
    return budget.evaluate(I["requests"], I["target_pct"], I["baseline"][0], I["baseline"][1],
                           I["candidate"][0], I["candidate"][1] if cf is None else cf, tc)


def test_skyward_01_expected_outputs():
    r = run()
    assert r.allowed == E["allowed"]
    assert Decimal(r.savings_pct) == Decimal(str(E["savings_pct"]))
    assert Decimal(r.baseline.success_pct) == Decimal(str(E["baseline_pct"]))
    assert Decimal(r.candidate.success_pct) == Decimal(str(E["candidate_pct"]))
    assert r.decision == E["decision"]
    assert r.over_by == 5 and r.baseline.budget_left == 5 and r.candidate.budget_left == -5


def test_skyward_02_boundary_pass_at_10_fail_at_11():
    assert run(10).decision == "accept" and run(10).candidate.meets_target
    assert run(11).decision == "reject" and run(11).over_by == 1


def test_skyward_02_incomplete_telemetry_suppresses_conclusion():
    r = run(tc=False)
    assert r.decision == "inconclusive" and r.reasons == ["telemetry_incomplete"]


def test_boundary_zero_failures_and_all_failures():
    assert run(0).decision == "accept"
    assert run(I["requests"]).decision == "reject"


def test_boundary_floor_never_rounds_allowance_up():
    # 999 requests at 99.9% -> 0.999 failures allowed -> floor is 0
    assert budget.allowed_failures(999, "99.9") == 0
    assert budget.allowed_failures(1000, "99.9") == 1
    assert budget.allowed_failures(10000, 100) == 0


def test_no_saving_is_rejected_even_when_reliable():
    assert budget.evaluate(10000, "99.9", 100, 5, 100, 5).decision == "reject"
    assert budget.evaluate(10000, "99.9", 100, 5, 120, 0).reasons == ["no_cost_saving"]


@pytest.mark.parametrize("bad", [
    dict(requests=0), dict(requests=-5), dict(requests=1.5), dict(requests=True), dict(target_pct=0),
    dict(target_pct=101), dict(target_pct="NaN"), dict(target_pct="=1+1"), dict(candidate_failures=-1),
    dict(candidate_failures=10001), dict(candidate_cost=-1), dict(baseline_cost="1e999999999"),
    dict(candidate_cost="Infinity"), dict(candidate_failures="15"),
])
def test_adversarial_inputs_are_refused_not_guessed(bad):
    kw = dict(requests=10000, target_pct="99.9", baseline_cost=100, baseline_failures=5,
              candidate_cost=80, candidate_failures=15)
    kw.update(bad)
    with pytest.raises(budget.BudgetInputError):
        budget.evaluate(**kw)


def test_float_inputs_do_not_drift():
    # 0.1 + 0.2 style float noise must not flip a boundary decision
    r = budget.evaluate(10000, 99.9, 100.0, 5, 80.0, 10)
    assert r.allowed == 10 and r.decision == "accept" and r.savings_pct == "20"
