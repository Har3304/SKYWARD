"""Telemetry-derived quantities: percentiles, capacity replay, itemised cost, completeness."""
from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import datetime, timedelta, timezone
from decimal import ROUND_CEILING, Decimal

from .budget import D, _s


def percentile(values: Sequence[float], p: float) -> float | None:
    """Linear-interpolated percentile (inclusive method, same as numpy default)."""
    v = sorted(float(x) for x in values if x is not None)
    if not v:
        return None
    if len(v) == 1:
        return v[0]
    k = (len(v) - 1) * p / 100.0
    lo = int(k)
    hi = min(lo + 1, len(v) - 1)
    return v[lo] + (v[hi] - v[lo]) * (k - lo)


def completeness(timestamps: Iterable[datetime], start: datetime, end: datetime, step_s: int) -> dict:
    """Which expected buckets in [start, end) are missing."""
    def naive(t: datetime) -> datetime:
        return t if t.tzinfo is None else t.astimezone(timezone.utc).replace(tzinfo=None)
    have = {naive(t) for t in timestamps}
    start, end = naive(start), naive(end)
    missing, t, n = [], start, 0
    while t < end:
        n += 1
        if t not in have:
            missing.append(t.isoformat() + "Z")
        t += timedelta(seconds=step_s)
    return {"expected_buckets": n, "missing_buckets": missing, "complete": n > 0 and not missing}


def replay_bucket(requests: int, observed_failures: int, capacity: Decimal, spike: Decimal) -> dict:
    """Modeled failures for one bucket under a candidate capacity.

    demand  = ceil(requests * spike)
    carried = ceil(observed_failures * spike)        (failures not caused by capacity carry over)
    overflow= max(0, demand - capacity)              (requests above capacity are assumed to fail)
    modeled = min(demand, carried + ceil(overflow))
    This is a MODEL, not an observation.
    """
    demand = int((Decimal(requests) * spike).to_integral_value(ROUND_CEILING))
    carried = int((Decimal(observed_failures) * spike).to_integral_value(ROUND_CEILING))
    overflow = int(max(Decimal(0), Decimal(demand) - capacity).to_integral_value(ROUND_CEILING))
    return {"demand": demand, "carried": carried, "overflow": overflow,
            "failures": min(demand, carried + overflow)}


def replay(buckets: Sequence[dict], replicas: int, capacity_per_replica: object, spike: object = 1,
           spike_from: int | None = None, spike_to: int | None = None) -> dict:
    """Replay recorded demand against a configuration. `spike` multiplies demand in
    bucket indexes [spike_from, spike_to] (inclusive) or everywhere if unset."""
    cap = D(capacity_per_replica) * Decimal(replicas)
    sp = D(spike)
    if sp <= 0:
        raise ValueError("spike multiplier must be positive")
    rows, tot_req, tot_fail = [], 0, 0
    for i, b in enumerate(buckets):
        in_window = (spike_from is None or i >= spike_from) and (spike_to is None or i <= spike_to)
        r = replay_bucket(int(b["requests"]), int(b["failures"]), cap, sp if in_window else Decimal(1))
        util = (Decimal(r["demand"]) * Decimal(100) / cap) if cap > 0 else None
        rows.append({"ts": b["ts"], **r, "capacity": _s(cap),
                     "utilization_pct": None if util is None else float(util)})
        tot_req += r["demand"]
        tot_fail += r["failures"]
    return {"requests": tot_req, "failures": tot_fail, "buckets": rows, "capacity_per_bucket": _s(cap)}


def itemised_cost(replicas: int, hours: object, prices: dict[str, Decimal]) -> dict:
    """Cost = replicas * hours * price(replica_hour) + hours * price(lb_hour). Prices already in USD."""
    h = D(hours)
    items = []
    for sku, qty in (("replica_hour", Decimal(replicas) * h), ("lb_hour", h)):
        if sku not in prices:
            raise KeyError(f"missing price for sku '{sku}'")
        items.append({"sku": sku, "quantity": _s(qty), "unit_price_usd": _s(prices[sku]),
                      "amount_usd": _s(qty * prices[sku])})
    return {"items": items, "total_usd": _s(sum((D(i["amount_usd"]) for i in items), Decimal(0)))}


def window_contribution(rows: Sequence[dict], lo: int, hi: int, allowed: int, cost_total: object) -> dict:
    """Share of the error budget and of spend attributable to bucket indexes [lo, hi]."""
    n = len(rows)
    if n == 0 or lo < 0 or hi >= n or lo > hi:
        raise ValueError("window outside recorded buckets")
    sel = rows[lo:hi + 1]
    fails = sum(r["failures"] for r in sel)
    reqs = sum(r["demand"] for r in sel)
    total_f = sum(r["failures"] for r in rows)
    total_r = sum(r["demand"] for r in rows)
    spend = D(cost_total) * Decimal(hi - lo + 1) / Decimal(n)  # spend accrues per hour, not per request
    return {"failures": fails, "requests": reqs,
            "share_of_failures_pct": (fails * 100 / total_f) if total_f else 0.0,
            "share_of_requests_pct": (reqs * 100 / total_r) if total_r else 0.0,
            "budget_consumed_pct": (fails * 100 / allowed) if allowed else None,
            "spend_usd": _s(spend)}


def peak_exceedances(buckets: Sequence[dict], replicas: int, capacity_per_replica: object, bucket_s: int = 3600,
                     spike: object = 1) -> list[dict]:
    """Buckets whose recorded peak-minute rate is above the candidate's per-minute capacity.

    An hourly total can sit below hourly capacity while a burst inside the hour does not. Buckets without a
    recorded peak are skipped (unknown, not assumed safe elsewhere: see `peak_coverage` in the result)."""
    cap_min = D(capacity_per_replica) * Decimal(replicas) * Decimal(60) / Decimal(bucket_s)
    out = []
    for b in buckets:
        if b.get("peak_rpm") is None:
            continue
        peak = Decimal(b["peak_rpm"]) * D(spike)
        if peak > cap_min:
            out.append({"ts": b["ts"], "peak_rpm": float(peak), "capacity_rpm": float(cap_min)})
    return out
