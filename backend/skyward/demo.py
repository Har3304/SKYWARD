"""Demo workspace seeding. Uses the SAME ingestion and run code as real imports; no outcome is stored here."""
from __future__ import annotations

from pathlib import Path

from sqlalchemy import delete
from sqlalchemy.orm import Session

from . import ingest, runs
from . import services as S
from .models import (
    Approval,
    Ask,
    Audit,
    Evidence,
    Fact,
    Import,
    ImportRow,
    Proposal,
    Run,
    RunEvent,
    RunStep,
    Scenario,
    Trace,
)

DATA = Path(__file__).parent / "demo_data"
ORDER = ["fx_rates", "prices", "dependencies", "resource_limits", "deploy_markers", "telemetry"]
DEMO_SCENARIO = {"source": "telemetry", "service": "checkout-api", "target_pct": "99.9",
                 "window_start": "2026-12-01T08:00:00Z", "window_end": "2026-12-01T18:00:00Z", "bucket_s": 3600,
                 "baseline_config": "prod-current", "candidate_replicas": 3,
                 "assumptions": {"spike_multiplier": "1", "spike_from": None, "spike_to": None}}


def wipe(db: Session, ws: str) -> None:
    for m in (Approval, Proposal, Evidence, Trace, Ask, RunEvent, RunStep, Run, Scenario, Fact, ImportRow, Import, Audit):
        db.execute(delete(m).where(m.workspace_id == ws))
    db.flush()


def seed(db: Session, ws: str, user: str) -> str:
    """Returns the id of the queued demo run (caller commits, then executes it)."""
    for kind in ORDER:
        imp = ingest.preview(db, ws, user, kind, f"{kind}.csv", (DATA / f"{kind}.csv").read_bytes())
        ingest.commit(db, imp)
    inputs = S.dump_inputs(S.parse_inputs(DEMO_SCENARIO))
    sc = Scenario(workspace_id=ws, name="Checkout API: 4 to 3 replicas", source="telemetry", inputs=inputs,
                  input_hash=S.input_hash(db, ws, inputs), created_by=user)
    db.add(sc)
    db.flush()
    run = Run(workspace_id=ws, scenario_id=sc.id, scenario_version=sc.version, input_hash=sc.input_hash,
              inputs=inputs, mode="offline", created_by=user)
    db.add(run)
    db.flush()
    return run.id


def run_now(run_id: str) -> None:
    runs.execute(run_id)
