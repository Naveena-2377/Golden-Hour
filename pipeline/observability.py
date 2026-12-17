"""Privacy-safe structured observability for M2 pipeline stages (Task 16).

Pipeline stages keep their contract-shaped return values and existing console
output.  This module adds the non-contract operational layer around them:

* routing ``run.notes`` and pack/gap reports carry safe version, count and
  timing metadata;
* the CLI can append one JSON object per command to a JSONL file via
  ``--log-file`` or the ``PIPELINE_LOG_FILE`` environment variable;
* every emitted value passes through an allow-by-shape sanitiser that drops
  coordinate/personal/secret keys and redacts credential patterns in text.

Nothing here performs I/O at import time and no logger writes unless a path is
explicitly configured.  Raw GPS coordinates, personal information, tokens,
passwords and ``.env`` contents are never emitted by pipeline code.
"""

from __future__ import annotations

import json
import math
import os
import re
import sqlite3
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ._common import (
    ConfigError,
    DataError,
    GapError,
    PackError,
    PackValidationError,
    PackVersionError,
    PipelineError,
    RoutingError,
    RoutingValidationError,
    WhatIfError,
    iso_utc,
)

SCHEMA_VERSION = 1
MAX_TEXT_LENGTH = 2000
MAX_DEPTH = 12

ENV_LOG_PATH = "PIPELINE_LOG_FILE"

# Any mapping key containing one of these word parts is omitted from events.
# This deliberately catches e.g. ``patient_lat`` or ``user_phone`` as well as
# the exact forbidden API keys.  Count fields such as ``demand_points`` are
# allowed by matching whole words.
_FORBIDDEN_KEY_PARTS = frozenset(
    {
        "lat",
        "lon",
        "lng",
        "latitude",
        "longitude",
        "gps",
        "coord",
        "coords",
        "coordinate",
        "coordinates",
        "phone",
        "email",
        "address",
        "name",
        "password",
        "passwd",
        "secret",
        "token",
        "authorization",
        "cookie",
        "jwt",
        "credential",
        "credentials",
        "apikey",
        "dsn",
        "database_url",
        "connection_string",
    }
)
_FORBIDDEN_EXACT_KEYS = frozenset(
    {
        "raw",
        "raw_gps",
        "raw_location",
        "env",
        "environ",
        "user_name",
        "point",
        "points",
        "geojson",
        "geometry",
        "features",
        "request",
    }
)

_URL_CREDENTIAL_RE = re.compile(r"([A-Za-z][A-Za-z0-9+.-]*://)([^/\s:@]+):([^/\s@]+)@")
_AUTH_HEADER_RE = re.compile(r"(?i)(authorization\s*[:=]\s*(?:bearer\s+)?)[^\s,;]+")
_BEARER_RE = re.compile(r"(?i)\b(bearer\s+)[A-Za-z0-9._~+/-]+=*")
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")
_SECRET_ASSIGNMENT_RE = re.compile(
    r"(?i)\b((?:password|passwd|secret|jwt_secret|token|api[_-]?key|"
    r"database_url|dsn|connection_string)\s*[=:]\s*)[^\s,;]+"
)
_OSRM_COORDS_RE = re.compile(r"(/table/v1/[^/\s?]+/)[^\s?]+")
_SECRET_ENV_LINE_RE = re.compile(
    r"(?im)^\s*[A-Z][A-Z0-9_]*(?:SECRET|PASSWORD|TOKEN|KEY|DSN)\s*=.*$"
)
_SECRET_VALUE_RE = re.compile(r"\b(?:sk|pk)_[A-Za-z0-9_]{12,}\b")
_USER_PROFILE_RE = re.compile(r"(?i)(?:[A-Za-z]:\\Users\\|/home/|/Users/)[^\\/\s]+")


class ObservabilityError(PipelineError):
    """A configured observability event could not be built or written."""


def redact_text(value: Any) -> str:
    """Return a single-line safe string with secret/PII patterns redacted."""
    text = str(value)
    text = _URL_CREDENTIAL_RE.sub(r"\1[REDACTED]@", text)
    text = _AUTH_HEADER_RE.sub(r"\1[REDACTED]", text)
    text = _BEARER_RE.sub(r"\1[REDACTED]", text)
    text = _JWT_RE.sub("[REDACTED_JWT]", text)
    text = _SECRET_ASSIGNMENT_RE.sub(r"\1[REDACTED]", text)
    text = _OSRM_COORDS_RE.sub(r"\1[REDACTED_COORDS]", text)
    text = _SECRET_ENV_LINE_RE.sub("[REDACTED_ENV_LINE]", text)
    text = _SECRET_VALUE_RE.sub("[REDACTED_KEY]", text)
    text = _USER_PROFILE_RE.sub("[USERPROFILE]", text)
    text = " ".join(text.split())
    if len(text) > MAX_TEXT_LENGTH:
        text = text[: MAX_TEXT_LENGTH - 3] + "..."
    return text


def _is_sensitive_key(key: str) -> bool:
    normalized = re.sub(r"[^a-z0-9]+", "_", key.lower()).strip("_")
    if not normalized:
        return False
    if normalized in _FORBIDDEN_EXACT_KEYS:
        return True
    parts = set(normalized.split("_"))
    return bool(parts & _FORBIDDEN_KEY_PARTS)


def sanitise_value(value: Any, *, _depth: int = 0) -> Any:
    """Recursively sanitise a JSON-like value for structured logging."""
    if _depth > MAX_DEPTH:
        return "[TRUNCATED_DEPTH]"
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, Mapping):
        cleaned: dict[str, Any] = {}
        for key, item in value.items():
            key_text = str(key)
            if _is_sensitive_key(key_text):
                continue
            cleaned[redact_text(key_text)] = sanitise_value(item, _depth=_depth + 1)
        return cleaned
    if isinstance(value, (list, tuple, set, frozenset)):
        items: Sequence[Any] = (
            sorted(value, key=str) if isinstance(value, (set, frozenset)) else value
        )
        return [sanitise_value(item, _depth=_depth + 1) for item in items]
    return redact_text(value)


def build_event(
    stage: str,
    *,
    status: str,
    duration_ms: float,
    details: Mapping[str, Any] | None = None,
    warnings: Sequence[str] | None = None,
    error: BaseException | str | None = None,
    error_category: str | None = None,
    timestamp: datetime | str | None = None,
) -> dict[str, Any]:
    """Build a JSON-serialisable, sanitised event record."""
    if status not in ("ok", "failed"):
        raise ObservabilityError(f"invalid observability status: {status!r}")
    if timestamp is None:
        stamp = iso_utc()
    elif isinstance(timestamp, datetime):
        stamp = iso_utc(timestamp)
    elif isinstance(timestamp, str):
        try:
            parsed = datetime.fromisoformat(timestamp)
        except ValueError as exc:
            raise ObservabilityError(f"invalid event timestamp: {timestamp!r}") from exc
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=UTC)
        stamp = iso_utc(parsed)
    else:
        raise ObservabilityError("event timestamp must be an ISO timestamp or datetime")
    category = error_category
    if error is not None and category is None:
        category = classify_error(error) if isinstance(error, BaseException) else "fatal"
    event: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "timestamp": stamp,
        "stage": redact_text(stage),
        "status": status,
        "duration_ms": round(max(0.0, float(duration_ms)), 3),
        "validation_failures": (
            error_validation_count(error)
            if isinstance(error, BaseException)
            else (1 if category == "validation" else 0)
        ),
        "warnings": [redact_text(item) for item in (warnings or ())],
    }
    if details:
        event["details"] = sanitise_value(dict(details))
    if error is not None:
        event["fatal"] = {
            "type": type(error).__name__ if isinstance(error, BaseException) else "error",
            "category": category or "fatal",
            "message": redact_text(error),
        }
    return event


def append_event(
    log_path: str | os.PathLike[str] | None, event: Mapping[str, Any]
) -> None:
    """Append one sanitised JSON line to ``log_path`` and fsync it."""
    if log_path is None:
        return
    path = Path(log_path)
    if not str(path).strip():
        raise ObservabilityError("log file path must be non-empty")
    safe_event = sanitise_value(dict(event))
    try:
        lines = json.dumps(
            safe_event,
            ensure_ascii=False,
            sort_keys=True,
            allow_nan=False,
            separators=(",", ":"),
        )
    except (TypeError, ValueError) as exc:
        raise ObservabilityError(f"cannot serialise observability event: {exc}") from exc
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(lines + "\n")
            handle.flush()
            os.fsync(handle.fileno())
    except OSError as exc:
        raise ObservabilityError(f"cannot append observability event {path}: {exc}") from exc


def configured_log_path(cli_value: str | os.PathLike[str] | None = None) -> Path | None:
    """Resolve an explicit ``--log-file`` or the ``PIPELINE_LOG_FILE`` env."""
    if cli_value is not None:
        text = os.fspath(cli_value).strip()
        if not text:
            raise ObservabilityError("--log-file must be a non-empty path")
        return Path(text)
    env_value = os.getenv(ENV_LOG_PATH)
    if env_value is None or not env_value.strip():
        return None
    return Path(env_value.strip())


def classify_error(exc: BaseException) -> str:
    """Return an actionable, stable category for a pipeline failure."""
    if isinstance(exc, KeyboardInterrupt):
        return "interrupted"
    if isinstance(exc, NotImplementedError):
        return "not_implemented"
    if isinstance(exc, PackVersionError):
        return "version_conflict"
    if isinstance(exc, PackValidationError):
        return "validation"
    if isinstance(exc, (ConfigError, DataError, ValueError, KeyError, TypeError)):
        return "validation"
    if isinstance(exc, RoutingValidationError):
        return "validation"
    if isinstance(exc, RoutingError):
        return "routing"
    if isinstance(exc, GapError):
        return "gap"
    if isinstance(exc, WhatIfError):
        return "whatif"
    if isinstance(exc, PackError):
        return "pack"
    if isinstance(exc, sqlite3.Error):
        return "database"
    if isinstance(exc, OSError):
        return "io"
    if isinstance(exc, PipelineError):
        return "pipeline"
    return "unexpected"


def error_validation_count(exc: BaseException) -> int:
    """Return 1 when a failure rejects invalid input/config/data, else 0."""
    return (
        1
        if classify_error(exc)
        in {"validation", "version_conflict", "gap", "whatif", "pack"}
        else 0
    )
