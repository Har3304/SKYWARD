"""Auth, roles, redaction, hashing and export sanitising."""
from __future__ import annotations

import hashlib
import json
import re
import secrets
from typing import Any

ROLES = ("owner", "analyst", "reviewer", "viewer", "presenter")
# capability -> roles
CAN = {
    "read": {"owner", "analyst", "reviewer", "viewer", "presenter"},
    "write": {"owner", "analyst"},                 # imports, scenarios, runs, asks
    "review": {"owner", "reviewer"},               # approvals
    "admin": {"owner"},                            # members, mode, policy, reset, raw originals
    "export": {"owner", "analyst", "reviewer", "viewer", "presenter"},
    "ask": {"owner", "analyst", "reviewer"},
}

SECRET_KEY_RE = re.compile(r"(password|passwd|passphrase|secret|api[_-]?key|private[_-]?key|credential|authorization"
                           r"|(?:^|[_\-.])(?:token|pwd|pass)(?:[_\-.]|$))", re.I)
SECRET_VALUE_RE = re.compile(r"(AKIA[0-9A-Z]{16}|hf_[A-Za-z0-9]{20,}|gsk_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9]{20,}|"
                             r"-----BEGIN [A-Z ]*PRIVATE KEY-----|Bearer\s+[A-Za-z0-9._\-]{16,})")
SENSITIVE_KEY_RE = re.compile(r"(?:^|[_\-.])(account|host|hostname|endpoint|ip|arn|subnet|vpc|email|owner|region|url)(?:[_\-.]|$)", re.IGNORECASE)
MASK, HIDDEN = "[redacted-secret]", "[hidden]"


def new_token() -> str:
    return "skw_" + secrets.token_urlsafe(32)


def hash_token(tok: str) -> str:
    return hashlib.sha256(tok.encode()).hexdigest()


def canonical_hash(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":"), default=str).encode()).hexdigest()


def redact_secrets(obj: Any) -> Any:
    """Always applied before anything is stored, logged, traced, sent to a model or returned."""
    if isinstance(obj, dict):
        return {k: (MASK if SECRET_KEY_RE.search(str(k)) and v not in (None, "") else redact_secrets(v))
                for k, v in obj.items()}
    if isinstance(obj, list):
        return [redact_secrets(v) for v in obj]
    if isinstance(obj, str):
        return SECRET_VALUE_RE.sub(MASK, obj)
    return obj


def redact_text(s: str) -> str:
    s = SECRET_VALUE_RE.sub(MASK, s)
    return re.sub(r"(?i)(\b(?:password|passwd|secret|token|api[_-]?key)\s*[=:]\s*)([^\s,;\"']+)", r"\1" + MASK, s)


def hide_sensitive(obj: Any) -> Any:
    """Presenter/viewer redaction: infrastructure identifiers are hidden, numbers stay."""
    if isinstance(obj, dict):
        if isinstance(obj.get("field"), str) and SENSITIVE_KEY_RE.search(obj["field"]):  # diff rows: {field, baseline, candidate}
            return {k: (HIDDEN if k in ("baseline", "candidate") and v is not None else v) for k, v in obj.items()}
        return {k: (HIDDEN if SENSITIVE_KEY_RE.search(str(k)) and isinstance(v, (str, int, float)) else hide_sensitive(v))
                for k, v in obj.items()}
    if isinstance(obj, list):
        return [hide_sensitive(v) for v in obj]
    return obj


def csv_cell(v: Any) -> str:
    """Neutralise spreadsheet formula injection (=, +, -, @, tab, CR) and quote."""
    s = "" if v is None else str(v)
    if s and s[0] in "=+-@\t\r" and not re.fullmatch(r"-?\d+(\.\d+)?", s):
        s = "'" + s
    return '"' + s.replace('"', '""') + '"'
