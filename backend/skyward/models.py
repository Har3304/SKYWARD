"""Relational model, schema version 1.

Conventions
- ids: random 96-bit url-safe strings (not enumerable). Every tenant row carries workspace_id.
- money / exact quantities: TEXT holding a canonical decimal string; unit named in the column comment.
- timestamps: timezone-naive UTC in the database, ISO-8601 with 'Z' at the API.
- `kind` on Evidence keeps the typed boundary: observed | calculated | suggestion | decision.
"""
from __future__ import annotations

import secrets
from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base

SCHEMA_VERSION = 1


def new_id() -> str:
    return secrets.token_urlsafe(12)


def now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def pk():
    return mapped_column(String(24), primary_key=True, default=new_id)


def ws_fk():
    return mapped_column(String(24), ForeignKey("workspaces.id", ondelete="CASCADE"), index=True, nullable=False)


class Workspace(Base):
    __tablename__ = "workspaces"
    id: Mapped[str] = pk()
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    kind: Mapped[str] = mapped_column(String(8), nullable=False, comment="fresh|demo")
    mode: Mapped[str] = mapped_column(String(10), default="offline", comment="offline|assisted|bounded")
    policy: Mapped[dict] = mapped_column(JSON, default=dict, comment="bounded-automation allowlist")
    theme_default: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = pk()
    workspace_id: Mapped[str] = ws_fk()
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    role: Mapped[str] = mapped_column(String(10), nullable=False, comment="owner|analyst|reviewer|viewer|presenter")
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, comment="sha256 of bearer token")
    theme: Mapped[dict | None] = mapped_column(JSON, comment="personal appearance prefs; overrides workspace default")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Import(Base):
    """One uploaded file. `raw` is the original bytes (secret-looking values masked at intake)."""
    __tablename__ = "imports"
    id: Mapped[str] = pk()
    workspace_id: Mapped[str] = ws_fk()
    kind: Mapped[str] = mapped_column(String(20), nullable=False,
                                      comment="telemetry|deploy_markers|dependencies|resource_limits|prices|fx_rates")
    filename: Mapped[str] = mapped_column(String(200), nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False, comment="hash of bytes as uploaded")
    raw: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    status: Mapped[str] = mapped_column(String(10), default="previewed", comment="previewed|committed|reverted")
    transform_version: Mapped[int] = mapped_column(Integer, default=0, comment="0 = nothing derived yet")
    created_by: Mapped[str] = mapped_column(String(24), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class ImportRow(Base):
    __tablename__ = "import_rows"
    id: Mapped[str] = pk()
    workspace_id: Mapped[str] = ws_fk()
    import_id: Mapped[str] = mapped_column(String(24), ForeignKey("imports.id", ondelete="CASCADE"), index=True)
    row_no: Mapped[int] = mapped_column(Integer, nullable=False)
    raw: Mapped[dict] = mapped_column(JSON, nullable=False, comment="row exactly as parsed")
    corrected: Mapped[dict | None] = mapped_column(JSON, comment="human correction overlay; raw is never edited")
    corrected_by: Mapped[str | None] = mapped_column(String(24))
    status: Mapped[str] = mapped_column(String(10), nullable=False, comment="accepted|rejected|duplicate")
    reason: Mapped[str | None] = mapped_column(String(300))


class Fact(Base):
    """Normalised record derived from an ImportRow (observed fact). One table, typed by `kind`.

    telemetry       : service, ts, data{requests:int, failures:int, cpu_pct:float, peak_rpm:int|null}
    deploy_markers  : service, ts, data{version, note}
    dependencies    : service(=source), data{target}
    resource_limits : service, data{config, replicas:int, capacity_per_replica:str req/hour, cpu_cores, mem_gb, settings{}}
    prices          : data{sku, unit, price_usd:str, price_original:str, currency}, valid_from, valid_to
    fx_rates        : data{currency, usd_per_unit:str}, valid_from, valid_to
    """
    __tablename__ = "facts"
    id: Mapped[str] = pk()
    workspace_id: Mapped[str] = ws_fk()
    import_id: Mapped[str] = mapped_column(String(24), ForeignKey("imports.id", ondelete="CASCADE"), index=True)
    row_id: Mapped[str] = mapped_column(String(24), nullable=False, comment="provenance: import_rows.id")
    transform_version: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    service: Mapped[str | None] = mapped_column(String(80))
    ts: Mapped[datetime | None] = mapped_column(DateTime, comment="UTC bucket start")
    valid_from: Mapped[datetime | None] = mapped_column(DateTime)
    valid_to: Mapped[datetime | None] = mapped_column(DateTime, comment="exclusive; NULL = open")
    natural_key: Mapped[str] = mapped_column(String(200), nullable=False, comment="duplicate detection key")
    data: Mapped[dict] = mapped_column(JSON, nullable=False)
    __table_args__ = (UniqueConstraint("workspace_id", "kind", "natural_key", name="uq_fact_natural"),
                      Index("ix_fact_lookup", "workspace_id", "kind", "service", "ts"))


class Scenario(Base):
    __tablename__ = "scenarios"
    id: Mapped[str] = pk()
    workspace_id: Mapped[str] = ws_fk()
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    source: Mapped[str] = mapped_column(String(10), nullable=False, comment="direct|telemetry")
    inputs: Mapped[dict] = mapped_column(JSON, nullable=False, comment="validated ScenarioInputs")
    version: Mapped[int] = mapped_column(Integer, default=1)
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False, comment="sha256 of inputs + referenced facts")
    created_by: Mapped[str] = mapped_column(String(24), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Run(Base):
    __tablename__ = "runs"
    id: Mapped[str] = pk()
    workspace_id: Mapped[str] = ws_fk()
    scenario_id: Mapped[str] = mapped_column(String(24), ForeignKey("scenarios.id", ondelete="CASCADE"), index=True)
    scenario_version: Mapped[int] = mapped_column(Integer, nullable=False)
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    inputs: Mapped[dict] = mapped_column(JSON, nullable=False, comment="frozen copy of scenario inputs")
    mode: Mapped[str] = mapped_column(String(10), nullable=False)
    status: Mapped[str] = mapped_column(String(12), default="queued",
                                        comment="queued|running|paused|completed|failed|cancelled|interrupted")
    step_through: Mapped[bool] = mapped_column(Boolean, default=False)
    steps_allowed: Mapped[int] = mapped_column(Integer, default=0, comment="step-through credit")
    cancel_requested: Mapped[bool] = mapped_column(Boolean, default=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(80))
    result: Mapped[dict | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(String(300))
    created_by: Mapped[str] = mapped_column(String(24), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    __table_args__ = (UniqueConstraint("workspace_id", "idempotency_key", name="uq_run_idem"),)


class RunStep(Base):
    """Checkpoint: a completed step is never recomputed on resume."""
    __tablename__ = "run_steps"
    id: Mapped[str] = pk()
    workspace_id: Mapped[str] = ws_fk()
    run_id: Mapped[str] = mapped_column(String(24), ForeignKey("runs.id", ondelete="CASCADE"), index=True)
    idx: Mapped[int] = mapped_column(Integer, nullable=False)
    name: Mapped[str] = mapped_column(String(30), nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, comment="completed|failed|skipped")
    output: Mapped[dict | None] = mapped_column(JSON)
    duration_ms: Mapped[float] = mapped_column(Float, default=0)
    finished_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    __table_args__ = (UniqueConstraint("run_id", "idx", name="uq_step"),)


class RunEvent(Base):
    __tablename__ = "run_events"
    id: Mapped[str] = pk()
    workspace_id: Mapped[str] = ws_fk()
    run_id: Mapped[str] = mapped_column(String(24), ForeignKey("runs.id", ondelete="CASCADE"), index=True)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    type: Mapped[str] = mapped_column(String(30), nullable=False)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    ts: Mapped[datetime] = mapped_column(DateTime, default=now)
    __table_args__ = (UniqueConstraint("run_id", "seq", name="uq_event_seq"),)


class Trace(Base):
    """What a role decided and which tool it used. Never stores model reasoning text."""
    __tablename__ = "traces"
    id: Mapped[str] = pk()
    workspace_id: Mapped[str] = ws_fk()
    run_id: Mapped[str | None] = mapped_column(String(24), index=True)
    ask_id: Mapped[str | None] = mapped_column(String(24), index=True)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    actor: Mapped[str] = mapped_column(String(20), nullable=False,
                                       comment="fixed_workflow|live_model|replayed_model|verifier")
    decision: Mapped[str] = mapped_column(String(300), nullable=False)
    tool: Mapped[str | None] = mapped_column(String(40))
    params: Mapped[dict] = mapped_column(JSON, default=dict, comment="sanitised")
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    evidence_refs: Mapped[list] = mapped_column(JSON, default=list)
    duration_ms: Mapped[float] = mapped_column(Float, default=0)
    cost_usd: Mapped[str | None] = mapped_column(String(30), comment="NULL = unknown; '0' only for local code")
    ts: Mapped[datetime] = mapped_column(DateTime, default=now)


class Evidence(Base):
    __tablename__ = "evidence"
    id: Mapped[str] = pk()
    workspace_id: Mapped[str] = ws_fk()
    run_id: Mapped[str] = mapped_column(String(24), ForeignKey("runs.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(12), nullable=False, comment="observed|calculated|suggestion|decision")
    key: Mapped[str] = mapped_column(String(60), nullable=False)
    label: Mapped[str] = mapped_column(String(160), nullable=False)
    value: Mapped[dict] = mapped_column(JSON, nullable=False)
    unit: Mapped[str | None] = mapped_column(String(30))
    source: Mapped[str] = mapped_column(String(300), nullable=False, comment="formula or provenance of the value")
    modeled: Mapped[bool] = mapped_column(Boolean, default=False)


class Proposal(Base):
    __tablename__ = "proposals"
    id: Mapped[str] = pk()
    workspace_id: Mapped[str] = ws_fk()
    run_id: Mapped[str] = mapped_column(String(24), ForeignKey("runs.id", ondelete="CASCADE"), index=True)
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(160), nullable=False)
    diff: Mapped[list] = mapped_column(JSON, nullable=False, comment="sandbox diff only; never applied anywhere")
    rollback: Mapped[list] = mapped_column(JSON, nullable=False)
    decision: Mapped[str] = mapped_column(String(14), nullable=False, comment="engine outcome: accept|reject|inconclusive")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Approval(Base):
    """Human decision. Valid only while input_hash matches the scenario and expiry is in the future."""
    __tablename__ = "approvals"
    id: Mapped[str] = pk()
    workspace_id: Mapped[str] = ws_fk()
    proposal_id: Mapped[str] = mapped_column(String(24), ForeignKey("proposals.id", ondelete="CASCADE"), index=True)
    input_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    action: Mapped[str] = mapped_column(String(20), nullable=False, comment="approve_change|reject_change")
    reviewer_id: Mapped[str] = mapped_column(String(24), nullable=False)
    note: Mapped[str] = mapped_column(String(500), default="")
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    revoked: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)


class Audit(Base):
    __tablename__ = "audit_log"
    id: Mapped[str] = pk()
    workspace_id: Mapped[str] = ws_fk()
    user_id: Mapped[str] = mapped_column(String(24), nullable=False)
    action: Mapped[str] = mapped_column(String(40), nullable=False)
    target: Mapped[str] = mapped_column(String(60), default="")
    detail: Mapped[dict] = mapped_column(JSON, default=dict)
    ts: Mapped[datetime] = mapped_column(DateTime, default=now)


class Ask(Base):
    __tablename__ = "asks"
    id: Mapped[str] = pk()
    workspace_id: Mapped[str] = ws_fk()
    run_id: Mapped[str] = mapped_column(String(24), index=True)
    question: Mapped[str] = mapped_column(Text, nullable=False)
    mode: Mapped[str] = mapped_column(String(10), nullable=False)
    answer: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_by: Mapped[str] = mapped_column(String(24), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
