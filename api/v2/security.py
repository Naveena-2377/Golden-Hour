"""Security controls for /v2 (prototype). Owner: M2 (M2-05).

One module holds: startup validation, log redaction, in-memory rate limits (REST per client IP,
WebSocket per session), and a request body size limit. Nothing here authenticates users or
terminates TLS. See docs/v2/08_SECURITY.md for the threat list and the tests that prove each control.

Wiring: api/v2/__init__.py install() calls install_security(app, settings) before the router is
included. That runs validate_startup, adds the middleware and stores the WebSocket limiter on
app.state.v2_ws_limiter for the voice gateway. Log redaction must be installed on the handlers
(install_log_redaction), because logger filters do not run for records propagated from child loggers.

Provider keys are read only to check that they are present and not placeholders. Their values are
never stored on a settings object, never logged and never named in an error message.
"""
from __future__ import annotations

import asyncio
import logging
import math
import os
import re
import time
from collections import OrderedDict
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from fastapi import FastAPI
from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from api.v2.config import ConfigError, V2Settings
from api.v2.errors import envelope, is_v2_path

log = logging.getLogger("golden_hour.security")

_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off"}

DEFAULT_MAX_REQUEST_BODY_BYTES = 262_144  # 256 KB, JSON bodies on /v2
AUDIO_UPLOAD_PATHS = frozenset({"/v2/intake/transcribe"})
AUDIO_UPLOAD_MAX_BYTES = 16_000 * 2 * 30 + 4_096  # 30 s of 16 kHz mono 16-bit PCM, plus headroom
DEFAULT_RATE_LIMIT_REST_BURST = 60
DEFAULT_RATE_LIMIT_REST_PER_MINUTE = 120
DEFAULT_RATE_LIMIT_WS_BURST = 50
DEFAULT_RATE_LIMIT_WS_PER_SECOND = 20
MIN_PROVIDER_KEY_LENGTH = 16
MAX_TRACKED_KEYS = 10_000

_PLACEHOLDER_MARKERS = (
    "placeholder", "changeme", "change-me", "your_", "your-", "replace", "example",
    "xxxx", "todo", "dummy", "<", ">",
)


class StartupConfigError(ConfigError):
    """Startup refused. The message names variables only, never their values."""


# ---- startup validation -------------------------------------------------------


@dataclass(frozen=True)
class SecuritySettings:
    enable_real_llm: bool = False
    enable_real_voice: bool = False
    allow_unsafe_demo_with_real: bool = False
    max_request_body_bytes: int = DEFAULT_MAX_REQUEST_BODY_BYTES
    rate_limit_rest_burst: int = DEFAULT_RATE_LIMIT_REST_BURST
    rate_limit_rest_per_minute: int = DEFAULT_RATE_LIMIT_REST_PER_MINUTE
    rate_limit_ws_burst: int = DEFAULT_RATE_LIMIT_WS_BURST
    rate_limit_ws_per_second: int = DEFAULT_RATE_LIMIT_WS_PER_SECOND


def _flag(env: Mapping[str, str], name: str) -> bool:
    raw = (env.get(name) or "false").strip().lower()
    if raw in _TRUE:
        return True
    if raw in _FALSE:
        return False
    raise StartupConfigError(f"{name} must be true or false")


def _positive_int(env: Mapping[str, str], name: str, default: int) -> int:
    raw = (env.get(name) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise StartupConfigError(f"{name} must be a positive integer") from exc
    if value <= 0:
        raise StartupConfigError(f"{name} must be a positive integer")
    return value


def parse_security_settings(env: Mapping[str, str]) -> SecuritySettings:
    return SecuritySettings(
        enable_real_llm=_flag(env, "ENABLE_REAL_LLM"),
        enable_real_voice=_flag(env, "ENABLE_REAL_VOICE"),
        allow_unsafe_demo_with_real=_flag(env, "ALLOW_UNSAFE_DEMO_WITH_REAL"),
        max_request_body_bytes=_positive_int(env, "MAX_REQUEST_BODY_BYTES", DEFAULT_MAX_REQUEST_BODY_BYTES),
        rate_limit_rest_burst=_positive_int(env, "RATE_LIMIT_REST_BURST", DEFAULT_RATE_LIMIT_REST_BURST),
        rate_limit_rest_per_minute=_positive_int(
            env, "RATE_LIMIT_REST_PER_MINUTE", DEFAULT_RATE_LIMIT_REST_PER_MINUTE),
        rate_limit_ws_burst=_positive_int(env, "RATE_LIMIT_WS_BURST", DEFAULT_RATE_LIMIT_WS_BURST),
        rate_limit_ws_per_second=_positive_int(
            env, "RATE_LIMIT_WS_PER_SECOND", DEFAULT_RATE_LIMIT_WS_PER_SECOND),
    )


def _has_placeholder_marker(value: str) -> bool:
    lowered = value.lower()
    return any(marker in lowered for marker in _PLACEHOLDER_MARKERS)


def _check_provider_key(env: Mapping[str, str], name: str, problems: list[str]) -> None:
    raw = (env.get(name) or "").strip()
    if not raw:
        problems.append(f"{name} is required because its real adapter is enabled")
    elif _has_placeholder_marker(raw) or len(raw) < MIN_PROVIDER_KEY_LENGTH:
        problems.append(f"{name} is a placeholder or too short; set a real key in .env (value not shown)")


def validate_startup(settings: V2Settings, env: Mapping[str, str] | None = None) -> SecuritySettings:
    """Refuse unsafe or incomplete configuration before the app serves requests.

    Rules:
    - Mock mode needs no provider key. A provider key is required only when its ENABLE_REAL_* flag is true.
    - Real mode requires DATABASE_URL and an OSRM_URL (http or https, not a placeholder).
    - Real mode refuses CORS_ORIGINS containing "*".
    - Real mode refuses DEMO_MODE=true together with ENABLE_REAL_LLM or ENABLE_REAL_VOICE, unless
      ALLOW_UNSAFE_DEMO_WITH_REAL=true is set explicitly (a logged, documented override).
    All problems are collected and raised together. Messages name variables, never values.
    """
    source: Mapping[str, str] = os.environ if env is None else env
    sec = parse_security_settings(source)
    problems: list[str] = []

    if not settings.is_mock:
        if not settings.database_url:
            problems.append("DATABASE_URL is required in real mode")
        elif _has_placeholder_marker(settings.database_url):
            problems.append("DATABASE_URL is a placeholder; set a real database path in .env")

        osrm = (source.get("OSRM_URL") or "").strip()
        if not osrm:
            problems.append("OSRM_URL is required in real mode")
        elif _has_placeholder_marker(osrm) or not osrm.startswith(("http://", "https://")):
            problems.append("OSRM_URL must be an http or https URL and must not be a placeholder")

        if "*" in settings.cors_origins:
            problems.append("CORS_ORIGINS must not contain '*' in real mode")

        real_adapter = sec.enable_real_llm or sec.enable_real_voice
        if settings.demo_mode and real_adapter:
            if sec.allow_unsafe_demo_with_real:
                log.warning("startup override ALLOW_UNSAFE_DEMO_WITH_REAL is set: demo mode with real adapters")
            else:
                problems.append(
                    "DEMO_MODE=true with ENABLE_REAL_LLM or ENABLE_REAL_VOICE is refused in real mode; "
                    "set DEMO_MODE=false, or set ALLOW_UNSAFE_DEMO_WITH_REAL=true to override")

    if sec.enable_real_llm:
        _check_provider_key(source, "ANTHROPIC_API_KEY", problems)
    if sec.enable_real_voice:
        _check_provider_key(source, "SARVAM_API_KEY", problems)  # speech-to-text (Saaras)
        _check_provider_key(source, "VAKYAM_API_KEY", problems)  # text-to-speech

    if problems:
        raise StartupConfigError("startup refused: " + "; ".join(problems))
    return sec


# ---- log redaction -------------------------------------------------------------

_REDACTIONS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "[REDACTED_EMAIL]"),
    (re.compile(r"(?i)\b([A-Z0-9_]*(?:API_?KEY|SECRET|TOKEN|PASSWORD))(\s*[=:]\s*)(['\"]?)[^\s'\",;]+"),
     r"\1\2\3[REDACTED]"),
    (re.compile(r"\bsk-[A-Za-z0-9_-]{8,}"), "[REDACTED_KEY]"),
    (re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{8,}"), "Bearer [REDACTED]"),
    (re.compile(r"(?<![\w.])-?\d{1,3}\.\d{4,}(?!\d)"), "[REDACTED_COORD]"),
    # Phone-like: 10 or more contiguous digits, or the common grouped forms (+91 98765 43210, 98765 43210).
    # Plain dates such as 2026-12-19 are not matched.
    (re.compile(r"(?<![\w.])\+?\d{10,}(?!\d)(?!\.\d)"), "[REDACTED_NUMBER]"),
    (re.compile(r"(?<![\w.])\+?\d{1,3}[ -]\d{4,5}[ -]\d{4,6}(?!\d)"), "[REDACTED_NUMBER]"),
    (re.compile(r"(?<![\w.])\d{5}[ -]\d{5}(?!\d)"), "[REDACTED_NUMBER]"),
)


def redact(text: str) -> str:
    """Redact API keys, phone-like digit runs (10 or more digits), emails and GPS coordinates
    (decimals with 4 or more places). Over-redaction is accepted: safety over fidelity."""
    for pattern, replacement in _REDACTIONS:
        text = pattern.sub(replacement, text)
    return text


class RedactingFilter(logging.Filter):
    """Rewrites each record's message, traceback and stack text through redact()."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except (TypeError, ValueError):  # a bad format string must not leak its arguments
            message = str(record.msg)
        record.msg = redact(message)
        record.args = ()
        if record.exc_info and not record.exc_text:
            record.exc_text = redact(logging.Formatter().formatException(record.exc_info))
        if record.stack_info:
            record.stack_info = redact(record.stack_info)
        return True


def install_log_redaction(logger: logging.Logger | None = None) -> None:
    """Attach RedactingFilter to every handler of the logger (default: root). Idempotent."""
    target = logger or logging.getLogger()
    for handler in target.handlers:
        if not any(isinstance(f, RedactingFilter) for f in handler.filters):
            handler.addFilter(RedactingFilter())


# ---- rate limiting ---------------------------------------------------------------


class TokenBucket:
    """Classic token bucket. try_take returns 0.0 when allowed, else seconds until a retry can succeed."""

    def __init__(self, capacity: float, refill_per_second: float,
                 clock: Callable[[], float] = time.monotonic) -> None:
        if capacity <= 0 or refill_per_second <= 0:
            raise ValueError("capacity and refill rate must be positive")
        self.capacity = float(capacity)
        self.refill_per_second = float(refill_per_second)
        self._clock = clock
        self._tokens = self.capacity
        self._last = clock()

    def try_take(self, cost: float = 1.0) -> float:
        now = self._clock()
        elapsed = max(0.0, now - self._last)
        self._last = now
        self._tokens = min(self.capacity, self._tokens + elapsed * self.refill_per_second)
        if self._tokens >= cost:
            self._tokens -= cost
            return 0.0
        return (cost - self._tokens) / self.refill_per_second


class KeyedRateLimiter:
    """One token bucket per key (client IP for REST, session_id for WebSocket).

    Memory is bounded: when MAX_TRACKED_KEYS is reached, the least recently used key is dropped.
    A dropped key starts with a full bucket again. This is a known prototype limitation.
    """

    def __init__(self, capacity: float, refill_per_second: float, *, max_keys: int = MAX_TRACKED_KEYS,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self._capacity = capacity
        self._refill = refill_per_second
        self._max_keys = max_keys
        self._clock = clock
        self._buckets: OrderedDict[str, TokenBucket] = OrderedDict()

    def try_take(self, key: str) -> float:
        bucket = self._buckets.get(key)
        if bucket is None:
            if len(self._buckets) >= self._max_keys:
                self._buckets.popitem(last=False)
            bucket = TokenBucket(self._capacity, self._refill, clock=self._clock)
            self._buckets[key] = bucket
        else:
            self._buckets.move_to_end(key)
        return bucket.try_take()

    def forget(self, key: str) -> None:
        """Call when a WebSocket session closes so its bucket is released."""
        self._buckets.pop(key, None)

    def __len__(self) -> int:
        return len(self._buckets)


def rest_limiter_for(sec: SecuritySettings, clock: Callable[[], float] = time.monotonic) -> KeyedRateLimiter:
    return KeyedRateLimiter(sec.rate_limit_rest_burst, sec.rate_limit_rest_per_minute / 60.0, clock=clock)


def ws_limiter_for(sec: SecuritySettings, clock: Callable[[], float] = time.monotonic) -> KeyedRateLimiter:
    return KeyedRateLimiter(sec.rate_limit_ws_burst, float(sec.rate_limit_ws_per_second), clock=clock)


def _client_key(scope: Scope) -> str:
    client = scope.get("client")
    return str(client[0]) if client else "unknown"


class RestRateLimitMiddleware:
    """Per client IP token bucket for /v2 HTTP requests. Over the limit: 429 with the error envelope."""

    def __init__(self, app: ASGIApp, *, limiter: KeyedRateLimiter) -> None:
        self.app = app
        self.limiter = limiter

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not is_v2_path(scope["path"]):
            await self.app(scope, receive, send)
            return
        retry_after = self.limiter.try_take(_client_key(scope))
        if retry_after > 0:
            response = envelope(Request(scope), "RATE_LIMITED", retryable=True, status=429)
            response.headers["Retry-After"] = str(max(1, math.ceil(retry_after)))
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)


class _Replay:
    """Serves an already-read request body once.

    After the body it waits without returning, so that streaming responses such as
    FileResponse keep sending. Returning http.disconnect here would make them stop
    early and send an empty body. The wait ends when the response task is cancelled.
    """

    def __init__(self, body: bytes) -> None:
        self._body = body
        self._sent = False
        self._never = asyncio.Event()

    async def __call__(self) -> Message:
        if not self._sent:
            self._sent = True
            return {"type": "http.request", "body": self._body, "more_body": False}
        await self._never.wait()
        return {"type": "http.disconnect"}


class RequestBodyLimitMiddleware:
    """Rejects /v2 HTTP bodies over max_bytes with 413 and the error envelope.

    The declared Content-Length is checked first. Chunked bodies are read up to the limit, then the
    rest is refused. Only a body within the limit is passed on, replayed from memory.
    """

    def __init__(self, app: ASGIApp, *, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    def _limit_for(self, path: str) -> int:
        # Audio uploads: 30 seconds of 16 kHz mono 16-bit PCM plus a little headroom. Everything else keeps the JSON limit.
        return AUDIO_UPLOAD_MAX_BYTES if path in AUDIO_UPLOAD_PATHS else self.max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not is_v2_path(scope["path"]):
            await self.app(scope, receive, send)
            return
        limit = self._limit_for(scope["path"])
        declared = dict(scope.get("headers") or []).get(b"content-length")
        if declared is not None:
            try:
                too_big = int(declared) > limit
            except ValueError:
                too_big = True
            if too_big:
                await self._reject(scope, receive, send, limit)
                return
        body = bytearray()
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            body.extend(message.get("body", b""))
            if len(body) > limit:
                await self._reject(scope, receive, send, limit)
                return
            if not message.get("more_body", False):
                break
        await self.app(scope, _Replay(bytes(body)), send)

    async def _reject(self, scope: Scope, receive: Receive, send: Send, limit: int) -> None:
        response = envelope(
            Request(scope), "INVALID_REQUEST", status=413,
            message="The request body is too large.", details={"max_bytes": limit},
        )
        await response(scope, receive, send)


# ---- wiring ----------------------------------------------------------------------


def install_security(app: FastAPI, settings: V2Settings, env: Mapping[str, str] | None = None) -> SecuritySettings:
    """Run validate_startup, install log redaction, add the middleware and store the limiters.

    Called from api/v2/__init__.py install(). Raises StartupConfigError when the config is unsafe.
    """
    sec = validate_startup(settings, env)
    install_log_redaction()
    rest = rest_limiter_for(sec)
    ws = ws_limiter_for(sec)
    app.state.v2_security = sec
    app.state.v2_rest_limiter = rest
    app.state.v2_ws_limiter = ws
    app.add_middleware(RequestBodyLimitMiddleware, max_bytes=sec.max_request_body_bytes)
    app.add_middleware(RestRateLimitMiddleware, limiter=rest)
    return sec


__all__: list[str] = [
    "KeyedRateLimiter",
    "RedactingFilter",
    "RequestBodyLimitMiddleware",
    "RestRateLimitMiddleware",
    "SecuritySettings",
    "StartupConfigError",
    "TokenBucket",
    "install_log_redaction",
    "install_security",
    "parse_security_settings",
    "redact",
    "rest_limiter_for",
    "validate_startup",
    "ws_limiter_for",
]
