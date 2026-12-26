"""Anonymous case log for POST /v1/events (docs/05_API_CONTRACT.md, FR-25).

Stores the event rows described by the contract in their own SQLite file (settings.CASE_LOG_DB_PATH). The table
definition is the case_event table from api/migrations/001_init.sql, with IF NOT EXISTS added so it can be created on
first write. Coordinates and personal keys are refused, never stored. Writes are idempotent on (case_id, seq).
"""
from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from api import settings

MAX_BATCH = 100
MAX_PAYLOAD_BYTES = 2048
EVENT_TYPES = frozenset({
    "session_start", "lang_change", "location_fixed", "location_manual", "off_coverage",
    "gps_denied", "answer", "result", "tap_call_108", "tap_call_112", "tap_navigate",
    "tap_call_hospital", "handover_view", "override_108", "decision_ms",
    # Sent by the helper's navigation screen; not in the contract table yet. Accepted with the same privacy rules.
    "nav_report_tap",
})
FORBIDDEN_KEYS = frozenset({"lat", "lon", "latitude", "longitude", "name", "phone", "email", "photo"})
CASE_ID_RE = re.compile(r"^[A-Za-z0-9-]{8,64}$")
VERSION_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")

_DDL = """
CREATE TABLE IF NOT EXISTS case_event (
  case_id  TEXT NOT NULL,
  seq      INTEGER NOT NULL,
  ts       TEXT NOT NULL,
  type     TEXT NOT NULL,
  payload  TEXT NOT NULL DEFAULT '{}',
  pack_version  TEXT,
  rules_version TEXT,
  PRIMARY KEY (case_id, seq)
);
CREATE INDEX IF NOT EXISTS idx_case_ts ON case_event(ts);
"""


class PrivacyRejected(ValueError):
    """A payload carried a personal or location key."""


def has_forbidden_key(value: Any) -> bool:
    if isinstance(value, dict):
        return any(str(k).lower() in FORBIDDEN_KEYS or has_forbidden_key(v) for k, v in value.items())
    if isinstance(value, list):
        return any(has_forbidden_key(v) for v in value)
    return False


def _connect(path: Path | None = None) -> sqlite3.Connection:
    target = Path(path or settings.CASE_LOG_DB_PATH)
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), timeout=5, isolation_level=None)
    conn.executescript(_DDL)
    return conn


def store_events(body: dict, path: Path | None = None) -> dict:
    """Insert a validated batch. Returns {accepted, duplicates}. Raises PrivacyRejected or ValueError."""
    case_id = body["case_id"]
    pack_version = body["pack_version"]
    rules_version = body["rules_version"]
    rows = []
    for ev in body["events"]:
        if ev["type"] not in EVENT_TYPES:
            raise ValueError(f"unknown event type: {ev['type']}")
        if has_forbidden_key(ev.get("payload", {})):
            raise PrivacyRejected("payload contains a forbidden key")
        payload = json.dumps(ev.get("payload", {}), separators=(",", ":"), ensure_ascii=False)
        if len(payload.encode("utf-8")) > MAX_PAYLOAD_BYTES:
            raise ValueError("payload too large")
        rows.append((case_id, ev["seq"], ev["ts"], ev["type"], payload, pack_version, rules_version))
    accepted = 0
    conn = _connect(path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        for row in rows:
            cur = conn.execute(
                "INSERT OR IGNORE INTO case_event (case_id, seq, ts, type, payload, pack_version, rules_version) VALUES (?,?,?,?,?,?,?)",
                row,
            )
            accepted += cur.rowcount
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
    finally:
        conn.close()
    return {"accepted": accepted, "duplicates": len(rows) - accepted}


__all__ = ["CASE_ID_RE", "EVENT_TYPES", "MAX_BATCH", "VERSION_RE", "PrivacyRejected", "has_forbidden_key", "store_events"]
