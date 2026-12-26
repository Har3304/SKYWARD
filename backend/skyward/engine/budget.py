"""Pure reliability-budget arithmetic. No I/O, no rounding (Decimal / exact ints).

Every function here is deterministic. Presentation rounding happens in the UI/export layer.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from decimal import ROUND_FLOOR, Decimal, InvalidOperation
from typing import Any


class BudgetInputError(ValueError):
    """Raised for inputs that cannot be evaluated (reported to the caller, never guessed)."""


def D(x: Any) -> Decimal:
    if isinstance(x, bool) or x is None:
        raise BudgetInputError("numeric value required")
    try:
        d = Decimal(str(x))
    except (InvalidOperation, ValueError) as e:
        raise BudgetInputError(f"not a number: {x!r}") from e
    if not d.is_finite():
        raise BudgetInputError("finite number required")
    if d != 0 and abs(d.adjusted()) > 15:
        raise BudgetInputError("number outside supported range (1e-15 .. 1e15)")
    return d


def allowed_failures(requests: int, target_pct: Any) -> int:
    """Largest whole number of failed requests that still meets the success target.

    allowed = floor(requests * (100 - target_pct) / 100)
    """
    t = D(target_pct)
    if isinstance(requests, bool) or not isinstance(requests, int):
        raise BudgetInputError("requests must be a whole number")
    if requests <= 0:
        raise BudgetInputError("requests must be positive")
    if not (Decimal(0) < t <= Decimal(100)):
        raise BudgetInputError("target_pct must be in (0, 100]")
    return int((Decimal(requests) * (Decimal(100) - t) / Decimal(100)).to_integral_value(ROUND_FLOOR))


def success_pct(requests: int, failures: int) -> Decimal:
    return Decimal(requests - failures) * Decimal(100) / Decimal(requests)


@dataclass(frozen=True)
class OptionResult:
    cost: str
    failures: int
    success_pct: str
    budget_left: int
    meets_target: bool


@dataclass(frozen=True)
class BudgetResult:
    requests: int
    target_pct: str
    allowed: int
    baseline: OptionResult
    candidate: OptionResult
    savings_abs: str
    savings_pct: str | None
    over_by: int
    decision: str            # accept | reject | inconclusive
    reasons: list[str]
    telemetry_complete: bool

    def as_dict(self) -> dict:
        return asdict(self)


def _s(d: Decimal) -> str:
    """Canonical, lossless decimal string (no exponent, trailing zeros trimmed)."""
    s = format(d.normalize(), "f")
    return "0" if s in ("-0", "") else s


def _option(requests: int, target: Decimal, allowed: int, cost: Any, failures: Any) -> OptionResult:
    c = D(cost)
    if c < 0:
        raise BudgetInputError("cost must not be negative")
    if isinstance(failures, bool) or not isinstance(failures, int):
        raise BudgetInputError("failures must be a whole number")
    if failures < 0 or failures > requests:
        raise BudgetInputError("failures must be between 0 and requests")
    sp = success_pct(requests, failures)
    return OptionResult(_s(c), failures, _s(sp), allowed - failures, failures <= allowed)


def evaluate(requests: int, target_pct: Any, baseline_cost: Any, baseline_failures: int,
             candidate_cost: Any, candidate_failures: int, telemetry_complete: bool = True) -> BudgetResult:
    """Decide whether a cheaper candidate may replace the baseline.

    accept  : candidate meets the target (failures <= allowed) and costs less than the baseline.
    reject  : candidate violates the target, or does not save money.
    inconclusive : telemetry incomplete -> no conclusion is offered (advice suppressed).
    """
    target = D(target_pct)
    allowed = allowed_failures(requests, target)
    b = _option(requests, target, allowed, baseline_cost, baseline_failures)
    c = _option(requests, target, allowed, candidate_cost, candidate_failures)
    bc, cc = D(baseline_cost), D(candidate_cost)
    savings_abs = bc - cc
    savings_pct = (savings_abs * Decimal(100) / bc) if bc > 0 else None
    reasons: list[str] = []
    if not telemetry_complete:
        decision = "inconclusive"
        reasons.append("telemetry_incomplete")
    elif not c.meets_target:
        decision = "reject"
        reasons.append("candidate_exceeds_failure_allowance")
    elif savings_abs <= 0:
        decision = "reject"
        reasons.append("no_cost_saving")
    else:
        decision = "accept"
        reasons.append("candidate_within_allowance_and_cheaper")
    if telemetry_complete and not b.meets_target:
        reasons.append("baseline_already_exceeds_allowance")
    return BudgetResult(requests, _s(target), allowed, b, c, _s(savings_abs),
                        None if savings_pct is None else _s(savings_pct),
                        max(0, c.failures - allowed), decision, reasons, telemetry_complete)


def pass_threshold(requests: int, target_pct: Any, candidate_failures: int) -> dict:
    """What would make the candidate pass: the largest passing failure count and the gap."""
    allowed = allowed_failures(requests, target_pct)
    return {"max_passing_failures": allowed, "first_failing_failures": allowed + 1,
            "current_failures": candidate_failures,
            "failures_to_remove": max(0, candidate_failures - allowed),
            "already_passes": candidate_failures <= allowed}
