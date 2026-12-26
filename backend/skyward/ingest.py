"""Ingestion: preview -> (correct) -> commit -> revert/reprocess. Originals are never modified."""
from __future__ import annotations

import csv
import hashlib
import io
import json
from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from .config import settings
from .engine.budget import BudgetInputError, D, _s
from .models import Fact, Import, ImportRow
from .security import redact_secrets, redact_text

KINDS = {
    "telemetry": ["service", "timestamp", "requests", "failures"],
    "deploy_markers": ["service", "timestamp", "version"],
    "dependencies": ["source", "target"],
    "resource_limits": ["service", "config", "replicas", "capacity_per_replica"],
    "prices": ["sku", "unit", "price", "currency", "valid_from"],
    "fx_rates": ["currency", "usd_per_unit", "valid_from"],
}
MAX_CELL = 2000


class IngestError(ValueError):
    pass


def parse_ts(v) -> datetime:
    """-> naive UTC. Accepts ISO-8601 with offset/Z or epoch seconds. Naive strings are refused."""
    s = str(v).strip()
    if not s:
        raise ValueError("timestamp missing")
    if s.replace(".", "", 1).isdigit():
        return datetime.fromtimestamp(float(s), timezone.utc).replace(tzinfo=None)
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError(f"timestamp not ISO-8601: {s[:40]}")
    if dt.tzinfo is None:
        raise ValueError("timestamp has no timezone offset (add Z or +hh:mm)")
    return dt.astimezone(timezone.utc).replace(tzinfo=None)


def _int(v, name, lo=0) -> int:
    s = str(v).strip()
    if not s.lstrip("-").isdigit():
        raise ValueError(f"{name} must be a whole number")
    n = int(s)
    if n < lo:
        raise ValueError(f"{name} must be >= {lo}")
    return n


def _name(v, name) -> str:
    s = str(v or "").strip()
    if not s or len(s) > 80:
        raise ValueError(f"{name} missing or longer than 80 characters")
    return s


def parse_file(kind: str, filename: str, raw: bytes) -> list[dict]:
    if kind not in KINDS:
        raise IngestError(f"unknown import kind '{kind}'")
    if len(raw) > settings.max_upload_bytes:
        raise IngestError(f"file exceeds {settings.max_upload_bytes} bytes")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise IngestError("file is not UTF-8 text")
    if "\x00" in text:
        raise IngestError("file contains NUL bytes")
    if filename.lower().endswith(".json"):
        try:
            data = json.loads(text)
        except json.JSONDecodeError as e:
            raise IngestError(f"invalid JSON: {e.msg}")
        if not isinstance(data, list) or not all(isinstance(r, dict) for r in data):
            raise IngestError("JSON import must be a list of objects")
        rows = data
    else:
        csv.field_size_limit(MAX_CELL * 4)
        try:
            rows = list(csv.DictReader(io.StringIO(text)))
        except csv.Error as e:
            raise IngestError(f"invalid CSV: {e}")
    if len(rows) > settings.max_rows:
        raise IngestError(f"more than {settings.max_rows} rows")
    out = []
    for r in rows:
        out.append({str(k).strip()[:60]: (v.strip()[:MAX_CELL] if isinstance(v, str) else v)
                    for k, v in r.items() if k is not None})
    return out


def _fx(db: Session, ws: str, currency: str, at: datetime) -> Decimal | None:
    if currency == "USD":
        return Decimal(1)
    for f in db.scalars(select(Fact).where(Fact.workspace_id == ws, Fact.kind == "fx_rates")):
        if f.data["currency"] == currency and f.valid_from <= at and (f.valid_to is None or at < f.valid_to):
            return D(f.data["usd_per_unit"])
    return None


def normalise(db: Session, ws: str, kind: str, r: dict) -> dict:
    """Validate one row and return the normalised fact fields. Raises ValueError with the reject reason."""
    missing = [c for c in KINDS[kind] if str(r.get(c, "") or "").strip() == ""]
    if missing:
        raise ValueError("missing required field(s): " + ", ".join(missing))
    try:
        if kind == "telemetry":
            svc, ts = _name(r["service"], "service"), parse_ts(r["timestamp"])
            req, fail = _int(r["requests"], "requests"), _int(r["failures"], "failures")
            if fail > req:
                raise ValueError("failures exceed requests")
            cpu = r.get("cpu_pct")
            cpu = None if cpu in (None, "") else float(D(cpu))
            if cpu is not None and not 0 <= cpu <= 100:
                raise ValueError("cpu_pct must be within 0..100")
            peak = r.get("peak_rpm")
            return dict(service=svc, ts=ts, natural_key=f"{svc}|{ts.isoformat()}",
                        data={"requests": req, "failures": fail, "cpu_pct": cpu,
                              "peak_rpm": None if peak in (None, "") else _int(peak, "peak_rpm")})
        if kind == "deploy_markers":
            svc, ts = _name(r["service"], "service"), parse_ts(r["timestamp"])
            ver = _name(r["version"], "version")
            return dict(service=svc, ts=ts, natural_key=f"{svc}|{ts.isoformat()}|{ver}",
                        data={"version": ver, "note": redact_text(str(r.get("note", "") or ""))[:200]})
        if kind == "dependencies":
            a, b = _name(r["source"], "source"), _name(r["target"], "target")
            if a == b:
                raise ValueError("a service cannot depend on itself")
            return dict(service=a, natural_key=f"{a}>{b}", data={"target": b})
        if kind == "resource_limits":
            svc, cfg = _name(r["service"], "service"), _name(r["config"], "config")
            cap = D(r["capacity_per_replica"])
            if cap <= 0:
                raise ValueError("capacity_per_replica must be positive")
            extra = {k: v for k, v in r.items() if k not in
                     ("service", "config", "replicas", "capacity_per_replica", "cpu_cores", "mem_gb") and v not in (None, "")}
            return dict(service=svc, natural_key=f"{svc}|{cfg}",
                        data={"config": cfg, "replicas": _int(r["replicas"], "replicas", 1),
                              "capacity_per_replica": _s(cap), "capacity_unit": "requests/hour",
                              "cpu_cores": r.get("cpu_cores") or None, "mem_gb": r.get("mem_gb") or None,
                              "settings": redact_secrets(extra)})
        if kind in ("prices", "fx_rates"):
            vf = parse_ts(r["valid_from"])
            vt = parse_ts(r["valid_to"]) if str(r.get("valid_to", "") or "").strip() else None
            if vt is not None and vt <= vf:
                raise ValueError("valid_to must be after valid_from")
            cur = _name(r["currency"], "currency").upper()
            if len(cur) != 3 or not cur.isalpha():
                raise ValueError("currency must be a 3-letter code")
            if kind == "fx_rates":
                rate = D(r["usd_per_unit"])
                if rate <= 0:
                    raise ValueError("usd_per_unit must be positive")
                return dict(valid_from=vf, valid_to=vt, natural_key=f"{cur}|{vf.isoformat()}",
                            data={"currency": cur, "usd_per_unit": _s(rate)})
            sku, price = _name(r["sku"], "sku"), D(r["price"])
            if price < 0:
                raise ValueError("price must not be negative")
            rate = _fx(db, ws, cur, vf)
            if rate is None:
                raise ValueError(f"missing dependency: no committed FX rate for {cur} valid at {vf.date()}")
            return dict(valid_from=vf, valid_to=vt, natural_key=f"{sku}|{vf.isoformat()}",
                        data={"sku": sku, "unit": _name(r["unit"], "unit"), "price_usd": _s(price * rate),
                              "price_original": _s(price), "currency": cur, "fx_usd_per_unit": _s(rate)})
    except BudgetInputError as e:
        raise ValueError(str(e))
    raise ValueError("unsupported kind")


def _classify(db: Session, imp: Import, rows: list[ImportRow]) -> None:
    """(Re)compute status/reason of every row from raw+corrected. Pure function of stored data."""
    existing = {k for (k,) in db.execute(select(Fact.natural_key).where(
        Fact.workspace_id == imp.workspace_id, Fact.kind == imp.kind, Fact.import_id != imp.id))}
    seen: dict[str, int] = {}
    for row in sorted(rows, key=lambda r: r.row_no):
        eff = {**row.raw, **(row.corrected or {})}
        try:
            n = normalise(db, imp.workspace_id, imp.kind, eff)
        except ValueError as e:
            row.status, row.reason = "rejected", str(e)[:300]
            continue
        k = n["natural_key"]
        if k in seen:
            row.status, row.reason = "duplicate", f"same key as row {seen[k]} in this file"
        elif k in existing:
            row.status, row.reason = "duplicate", "same key as an already committed record"
        else:
            seen[k] = row.row_no
            row.status, row.reason = "accepted", None


def summary(rows: list[ImportRow]) -> dict:
    out = {"accepted": 0, "rejected": 0, "duplicate": 0, "corrected": 0}
    for r in rows:
        out[r.status] += 1
        out["corrected"] += 1 if r.corrected else 0
    return out


def preview(db: Session, ws: str, user: str, kind: str, filename: str, raw: bytes) -> Import:
    parsed = parse_file(kind, filename, raw)
    cols = set().union(*[set(r) for r in parsed]) if parsed else set()
    absent = [c for c in KINDS[kind] if c not in cols]
    if parsed and absent:
        raise IngestError("missing column(s): " + ", ".join(absent))
    stored = _mask_original(filename, raw.decode("utf-8-sig"), cols)
    imp = Import(workspace_id=ws, kind=kind, filename=filename[:200], sha256=hashlib.sha256(raw).hexdigest(),
                 raw=stored, created_by=user)
    db.add(imp)
    db.flush()
    rows = [ImportRow(workspace_id=ws, import_id=imp.id, row_no=i + 1, raw=redact_secrets(r), status="rejected")
            for i, r in enumerate(parsed)]
    db.add_all(rows)
    _classify(db, imp, rows)
    db.flush()
    return imp


def _mask_original(filename: str, text: str, cols: set) -> bytes:
    """The stored original is the upload byte-for-byte unless it carries secrets; then only those values are masked.
    `sha256` always refers to the bytes as uploaded."""
    from .security import MASK, SECRET_KEY_RE
    if filename.lower().endswith(".json"):
        red = redact_secrets(json.loads(text))
        return (text if red == json.loads(text) else json.dumps(red, indent=1)).encode()
    secret_cols = [c for c in cols if SECRET_KEY_RE.search(c)]
    if secret_cols:
        rd = csv.DictReader(io.StringIO(text))
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=rd.fieldnames or [], lineterminator="\n", extrasaction="ignore")
        w.writeheader()
        for r in rd:
            w.writerow({k: (MASK if k in secret_cols and v else v) for k, v in r.items() if k is not None})
        text = buf.getvalue()
    return redact_text(text).encode()


def rows_of(db: Session, imp: Import) -> list[ImportRow]:
    return list(db.scalars(select(ImportRow).where(ImportRow.import_id == imp.id).order_by(ImportRow.row_no)))


def correct(db: Session, imp: Import, row: ImportRow, patch: dict, user: str) -> None:
    if imp.status == "committed":
        raise IngestError("revert the import before correcting rows")
    clean = {str(k)[:60]: (str(v)[:MAX_CELL] if v is not None else "") for k, v in patch.items()}
    row.corrected = redact_secrets({**(row.corrected or {}), **clean})
    row.corrected_by = user
    _classify(db, imp, rows_of(db, imp))


def commit(db: Session, imp: Import) -> int:
    if imp.status == "committed":
        raise IngestError("import already committed")
    rows = rows_of(db, imp)
    _classify(db, imp, rows)
    imp.transform_version += 1
    n = 0
    for row in rows:
        if row.status != "accepted":
            continue
        f = normalise(db, imp.workspace_id, imp.kind, {**row.raw, **(row.corrected or {})})
        db.add(Fact(workspace_id=imp.workspace_id, import_id=imp.id, row_id=row.id, kind=imp.kind,
                    transform_version=imp.transform_version, **f))
        n += 1
    imp.status = "committed"
    db.flush()
    return n


def revert(db: Session, imp: Import) -> int:
    """Remove every derived record of this import. Originals and row overlays stay."""
    n = db.execute(delete(Fact).where(Fact.import_id == imp.id)).rowcount
    imp.status = "reverted"
    db.flush()
    return n


def reprocess(db: Session, imp: Import) -> int:
    revert(db, imp)
    return commit(db, imp)
