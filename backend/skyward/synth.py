"""Seeded synthetic data generator (no real telemetry). Used by scripts/ and the benchmark."""
from __future__ import annotations

import math
import random
from datetime import datetime, timedelta

CAUSES = ("capacity", "deploy", "dependency")


def example(rng: random.Random, hours: int = 24) -> dict:
    """One service-day. Truth is simulated per MINUTE; methods only see the hourly export."""
    cause = rng.choice(CAUSES)
    base = rng.uniform(40, 160)                        # requests/minute
    cap_min = rng.uniform(25, 45)                      # capacity per replica, requests/minute
    peak = base * rng.uniform(1.5, 2.6)
    replicas = max(2, math.ceil(peak * rng.uniform(1.15, 1.7) / cap_min))
    burst_h = rng.randrange(6, hours - 4)
    deploy_h = rng.randrange(6, hours - 4)
    minutes = []
    for h in range(hours):
        diurnal = base + (peak - base) * max(0.0, math.sin(math.pi * (h - 4) / 14)) ** 2
        for m in range(60):
            d = diurnal * rng.uniform(0.9, 1.1)
            if h == burst_h and 10 <= m < 10 + rng.choice((3, 6, 12)):
                d *= rng.uniform(1.3, 2.2) if cause == "capacity" else rng.uniform(1.0, 1.25)
            minutes.append(int(d))
    bg = [0] * hours                                    # failures not caused by capacity
    dep = [0] * hours
    k = rng.randrange(2, 7)
    if cause == "deploy":
        for h in range(deploy_h, min(hours, deploy_h + 4)):
            bg[h] += k
    elif cause == "dependency":
        for h in rng.sample(range(hours), 3):
            bg[h] += k
            dep[h] += k + 1
    else:
        bg[rng.randrange(hours)] += 1
    return {"cause": cause, "minutes": minutes, "cap_min": cap_min, "replicas": replicas, "bg": bg, "dep": dep,
            "deploy_h": deploy_h, "burst_h": burst_h, "hours": hours}


def true_failures(ex: dict, replicas: int) -> int:
    cap = ex["cap_min"] * replicas
    over = sum(max(0, math.ceil(d - cap)) for d in ex["minutes"])
    return min(sum(ex["minutes"]), over + sum(ex["bg"]))


def hourly(ex: dict) -> list[dict]:
    """What a telemetry export would contain for the BASELINE configuration."""
    cap = ex["cap_min"] * ex["replicas"]
    out = []
    for h in range(ex["hours"]):
        mm = ex["minutes"][h * 60:(h + 1) * 60]
        over = sum(max(0, math.ceil(d - cap)) for d in mm)
        out.append({"requests": sum(mm), "failures": min(sum(mm), over + ex["bg"][h]), "peak_rpm": max(mm),
                    "cpu_pct": round(min(100.0, sum(mm) / 60 / cap * 100), 2)})
    return out


def to_csv(ex: dict, service: str = "svc", start: datetime = datetime(2026, 12, 1)) -> dict[str, str]:
    """Import-ready files for one example (telemetry, markers, dependencies, limits, prices)."""
    rows = hourly(ex)
    ts = [(start + timedelta(hours=h)).strftime("%Y-%m-%dT%H:00:00Z") for h in range(ex["hours"])]
    tel = "service,timestamp,requests,failures,cpu_pct,peak_rpm\n" + "".join(
        f"{service},{t},{r['requests']},{r['failures']},{r['cpu_pct']},{r['peak_rpm']}\n"
        f"{service}-db,{t},{r['requests'] // 2},{ex['dep'][h]},10,\n" for h, (t, r) in enumerate(zip(ts, rows, strict=True)))
    return {"telemetry": tel,
            "deploy_markers": f"service,timestamp,version\n{service},{ts[ex['deploy_h']]},v2\n",
            "dependencies": f"source,target\n{service},{service}-db\n",
            "resource_limits": f"service,config,replicas,capacity_per_replica\n{service},current,{ex['replicas']},{ex['cap_min'] * 60:.4f}\n",
            "prices": "sku,unit,price,currency,valid_from\nreplica_hour,hour,2,USD,2026-01-01T00:00:00Z\nlb_hour,hour,2,USD,2026-01-01T00:00:00Z\n",
            "window": (ts[0], (start + timedelta(hours=ex["hours"])).strftime("%Y-%m-%dT%H:00:00Z"))}
