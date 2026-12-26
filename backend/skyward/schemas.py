"""Typed API contracts (Pydantic)."""
from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
Num = int | float | str


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class OptionIn(Strict):
    cost: Num
    failures: int = Field(ge=0, strict=True)
    config: dict = Field(default_factory=dict)


class DirectInputs(Strict):
    source: Literal["direct"] = "direct"
    requests: int = Field(gt=0, le=10**12, strict=True)
    target_pct: Num
    baseline: OptionIn
    candidate: OptionIn
    telemetry_complete: bool = True
    currency: Literal["USD"] = "USD"


class Assumptions(Strict):
    spike_multiplier: Num = "1"
    spike_from: int | None = Field(default=None, ge=0)
    spike_to: int | None = Field(default=None, ge=0)


class TelemetryInputs(Strict):
    source: Literal["telemetry"] = "telemetry"
    service: Name
    target_pct: Num
    window_start: datetime
    window_end: datetime
    bucket_s: int = Field(default=3600, ge=60, le=86400)
    baseline_config: Name
    candidate_replicas: int = Field(ge=1, le=10000)
    assumptions: Assumptions = Field(default_factory=Assumptions)

    @field_validator("window_end")
    @classmethod
    def _order(cls, v, info):
        if "window_start" in info.data and v <= info.data["window_start"]:
            raise ValueError("window_end must be after window_start")
        return v


ScenarioInputs = Annotated[DirectInputs | TelemetryInputs, Field(discriminator="source")]


class ScenarioCreate(Strict):
    name: Name
    inputs: ScenarioInputs


class ScenarioUpdate(Strict):
    name: Name | None = None
    inputs: ScenarioInputs


class WorkspaceCreate(Strict):
    name: Name
    owner_name: Name = "Owner"


class MemberCreate(Strict):
    name: Name
    role: Literal["owner", "analyst", "reviewer", "viewer", "presenter"]


class RunCreate(Strict):
    scenario_id: str
    step_through: bool = False


class BrushIn(Strict):
    lo: int = Field(ge=0)
    hi: int = Field(ge=0)


class AskIn(Strict):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=500)]


class ApprovalIn(Strict):
    action: Literal["approve_change", "reject_change"]
    input_hash: Annotated[str, StringConstraints(min_length=64, max_length=64)]
    note: Annotated[str, StringConstraints(max_length=500)] = ""


class ModeIn(Strict):
    mode: Literal["offline", "assisted", "bounded"]


class PolicyIn(Strict):
    allow: list[Literal["auto_rerun_on_change", "auto_revoke_stale_approvals"]]


class RowPatch(Strict):
    corrected: dict[str, str | int | float | None]


HEX = Annotated[str, StringConstraints(pattern=r"^#[0-9A-Fa-f]{6}$")]


class ThemePrefs(Strict):
    """Versioned appearance document. Strict: unknown keys and bad tokens are refused."""
    version: Literal[1] = 1
    preset: Literal["neural-nexus", "porcelain", "blueprint", "copper-atelier", "orchid", "field-notes"] = "neural-nexus"
    scheme: Literal["preset", "light", "dark", "system"] = "preset"
    contrast: Literal["normal", "high"] = "normal"
    density: Literal["compact", "comfortable", "spacious"] = "comfortable"
    motion: Literal["full", "reduced", "off"] = "full"
    type_scale: float = Field(default=1.0, ge=0.85, le=1.4)
    accent: HEX | None = None
