from decimal import Decimal

import pytest

from skyward.engine import telemetry as T


def test_percentiles_interpolate():
    v = [10, 20, 30, 40, 50]
    assert (T.percentile(v, 50), T.percentile(v, 95), T.percentile(v, 100), T.percentile([], 50), T.percentile([7], 99)) == (30, 48.0, 50, None, 7)


def test_itemised_cost_is_exact_and_needs_every_price():
    c = T.itemised_cost(3, "10", {"replica_hour": Decimal("0.1"), "lb_hour": Decimal("0.2")})
    assert c["total_usd"] == "5" and [i["amount_usd"] for i in c["items"]] == ["3", "2"]      # 0.1 x 30 has no float drift
    with pytest.raises(KeyError):
        T.itemised_cost(3, 10, {"replica_hour": Decimal(1)})


def test_replay_overflow_and_spike_window():
    bk = [{"ts": "a", "requests": 100, "failures": 1}, {"ts": "b", "requests": 200, "failures": 0}]
    r = T.replay(bk, 1, "150")
    assert (r["failures"], r["buckets"][1]["overflow"]) == (51, 50)
    s = T.replay(bk, 1, "150", "2", 0, 0)
    assert s["buckets"][0]["demand"] == 200 and s["buckets"][0]["failures"] == 52 and s["buckets"][1]["demand"] == 200
    with pytest.raises(ValueError):
        T.replay(bk, 1, "150", "0")
