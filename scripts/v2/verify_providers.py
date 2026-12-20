"""Live access check for provider model IDs (plan M1-05). Owner: M1.

Reads provider keys and model IDs from .env inside Python (python-dotenv). Makes one tiny request per
provider and prints a JSON report to stdout. Keys, request bodies and response bodies are never printed.
Exit code 1 if any requested check does not return "ok".

Usage:
  ./.venv/Scripts/python.exe scripts/v2/verify_providers.py
  ./.venv/Scripts/python.exe scripts/v2/verify_providers.py --stt-audio path/to/sample.wav
  ./.venv/Scripts/python.exe scripts/v2/verify_providers.py --adapters

--adapters also calls the production adapter classes (core_v2/providers): one Haiku extraction on a
synthetic sentence, one Sarvam TTS call, and an STT round trip on that TTS audio. It sets ENABLE_REAL_LLM
and ENABLE_REAL_VOICE for this process only, and reports status, latency and error class. Keys are never
printed. This is an opt-in live check, not part of the test suite.
"""
from __future__ import annotations

import argparse
import base64
import datetime as dt
import json
import os
import struct
import sys
from pathlib import Path
from typing import Any

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]
ENV_PATH = ROOT / ".env"

# Endpoints and headers taken from the official docs, fetched 2026-12-19:
#   Anthropic: https://platform.claude.com/docs/en/api/messages (POST /v1/messages, x-api-key,
#              anthropic-version 2023-06-01 as in the minimal example on that page).
#   Sarvam TTS: https://docs.sarvam.ai/api-reference-docs/text-to-speech/convert
#   Sarvam STT: https://docs.sarvam.ai/api-reference-docs/speech-to-text/transcribe
ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
ANTHROPIC_VERSION = "2023-06-01"
SARVAM_TTS_URL = "https://api.sarvam.ai/text-to-speech"
SARVAM_STT_URL = "https://api.sarvam.ai/speech-to-text"
TIMEOUT = httpx.Timeout(30.0, connect=10.0)
MAX_STT_BYTES = 2_000_000  # the check is a minimal request, not a bulk upload

OK = "ok"
MODEL_NOT_FOUND = "model_not_found"
AUTH_FAILED = "auth_failed"
NETWORK_ERROR = "network_error"
UNKNOWN = "unknown"
SKIPPED = "skipped"


def load_env() -> dict[str, str]:
    """Read .env values in memory only. Never printed."""
    values: dict[str, str] = {}
    if ENV_PATH.exists():
        for key, value in dotenv_values(ENV_PATH).items():
            if value:
                values[key] = value
    return values


def classify(http_status: int, body_text: str) -> str:
    """Map an HTTP status to a report status. body_text is inspected only and never printed."""
    if 200 <= http_status < 300:
        return OK
    if http_status in (401, 403):
        return AUTH_FAILED
    lowered = body_text.lower()
    if http_status == 404 or (http_status == 400 and "model" in lowered):
        return MODEL_NOT_FOUND
    return UNKNOWN


def wav_info(data: bytes) -> dict[str, Any] | None:
    """Return sample rate, channels and bit depth if data is a RIFF/WAVE file, else None."""
    if len(data) < 44 or data[:4] != b"RIFF" or data[8:12] != b"WAVE":
        return None
    index = data.find(b"fmt ")
    if index < 0 or index + 24 > len(data):
        return None
    channels, sample_rate = struct.unpack_from("<HI", data, index + 10)
    (bits,) = struct.unpack_from("<H", data, index + 22)
    return {"container": "wav", "sample_rate_hz": sample_rate, "channels": channels, "bits_per_sample": bits}


def check_anthropic(env: dict[str, str]) -> dict[str, Any]:
    model = env.get("ANTHROPIC_MODEL") or os.environ.get("ANTHROPIC_MODEL", "")
    result: dict[str, Any] = {"provider": "anthropic", "check": "messages", "model": model or None,
                              "endpoint": ANTHROPIC_URL}
    key = env.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_API_KEY", "")
    if not model:
        return {**result, "status": UNKNOWN, "http_status": None, "detail": "model id missing"}
    if not key:
        return {**result, "status": UNKNOWN, "http_status": None, "detail": "key missing"}
    headers = {"x-api-key": key, "anthropic-version": ANTHROPIC_VERSION, "content-type": "application/json"}
    body = {"model": model, "max_tokens": 5,
            "messages": [{"role": "user", "content": "Reply with the single word: ok"}]}
    try:
        with httpx.Client(timeout=TIMEOUT) as client:
            response = client.post(ANTHROPIC_URL, headers=headers, json=body)
    except httpx.HTTPError as exc:
        return {**result, "status": NETWORK_ERROR, "http_status": None, "detail": type(exc).__name__}
    return {**result, "status": classify(response.status_code, response.text),
            "http_status": response.status_code}


def check_sarvam_tts(env: dict[str, str]) -> dict[str, Any]:
    model = env.get("SARVAM_TTS_MODEL") or os.environ.get("SARVAM_TTS_MODEL", "")
    result: dict[str, Any] = {"provider": "sarvam", "check": "text-to-speech", "model": model or None,
                              "endpoint": SARVAM_TTS_URL}
    key = env.get("SARVAM_API_KEY") or os.environ.get("SARVAM_API_KEY", "")
    if not model:
        return {**result, "status": UNKNOWN, "http_status": None, "detail": "model id missing"}
    if not key:
        return {**result, "status": UNKNOWN, "http_status": None, "detail": "key missing"}
    headers = {"api-subscription-key": key, "content-type": "application/json"}
    body = {"text": "Golden Hour check.", "language_code": "en-IN", "model": model,
            "output_audio_codec": "linear16", "speech_sample_rate": 16000}
    try:
        with httpx.Client(timeout=TIMEOUT) as client:
            response = client.post(SARVAM_TTS_URL, headers=headers, json=body)
    except httpx.HTTPError as exc:
        return {**result, "status": NETWORK_ERROR, "http_status": None, "detail": type(exc).__name__}
    status = classify(response.status_code, response.text)
    result["http_status"] = response.status_code
    if status != OK:
        return {**result, "status": status}
    try:
        audios = response.json().get("audios") or []
        audio = base64.b64decode(audios[0])
    except (ValueError, KeyError, IndexError, TypeError):
        return {**result, "status": UNKNOWN, "detail": "response had no decodable audio"}
    info = wav_info(audio)
    if info is None:
        info = {"container": "raw_or_unknown", "sample_rate_hz": None,
                "detail": "no RIFF header; requested linear16 at 16000 Hz"}
    # Only the byte length and header format are kept. The audio itself is discarded.
    return {**result, "status": OK, "output_format": info, "audio_bytes": len(audio)}


def check_sarvam_stt(env: dict[str, str], audio_path: str | None) -> dict[str, Any]:
    model = env.get("SARVAM_STT_MODEL") or os.environ.get("SARVAM_STT_MODEL", "")
    result: dict[str, Any] = {"provider": "sarvam", "check": "speech-to-text", "model": model or None,
                              "endpoint": SARVAM_STT_URL}
    if not audio_path:
        return {**result, "status": SKIPPED, "detail": "no --stt-audio sample given"}
    path = Path(audio_path)
    if not path.is_file() or path.stat().st_size > MAX_STT_BYTES:
        return {**result, "status": UNKNOWN, "detail": "audio sample missing or too large"}
    key = env.get("SARVAM_API_KEY") or os.environ.get("SARVAM_API_KEY", "")
    if not key or not model:
        return {**result, "status": UNKNOWN, "http_status": None, "detail": "key or model missing"}
    headers = {"api-subscription-key": key}
    mime = "audio/wav" if path.suffix.lower() == ".wav" else "application/octet-stream"
    try:
        with httpx.Client(timeout=TIMEOUT) as client, path.open("rb") as handle:
            response = client.post(SARVAM_STT_URL, headers=headers, data={"model": model},
                                   files={"file": (path.name, handle, mime)})
    except httpx.HTTPError as exc:
        return {**result, "status": NETWORK_ERROR, "http_status": None, "detail": type(exc).__name__}
    status = classify(response.status_code, response.text)
    if status == OK:
        try:
            has_transcript = "transcript" in response.json()
        except ValueError:
            has_transcript = False
        if not has_transcript:
            status = UNKNOWN
    return {**result, "status": status, "http_status": response.status_code}


ADAPTER_PHRASE = "Golden Hour check. Patient has difficulty breathing."


def _adapter_error(exc: BaseException) -> dict[str, Any]:
    """Error class, status and reason only. The message is dropped because it may echo request data."""
    details = getattr(exc, "details", {}) or {}
    return {"status": getattr(exc, "code", type(exc).__name__), "error_class": type(exc).__name__,
            "reason": details.get("reason"), "http_status": details.get("status")}


def run_adapter_checks(env: dict[str, str]) -> list[dict[str, Any]]:
    """Exercise the production adapters once each. Flags are set for this process only."""
    import asyncio
    import time

    sys.path.insert(0, str(ROOT))
    for name, value in (("ENABLE_REAL_LLM", "true"), ("ENABLE_REAL_VOICE", "true")):
        os.environ[name] = value
    for name, value in env.items():  # the adapters read os.environ; values are never printed
        os.environ.setdefault(name, value)

    from core_v2.errors import CoreError
    from core_v2.providers import AnthropicLLMExtractor, ExtractionRequest, SarvamSTT, SarvamTTS

    async def collect_tts() -> bytes:
        return b"".join([c async for c in SarvamTTS().synthesize(ADAPTER_PHRASE, language="en")])

    async def frames(pcm: bytes):
        for index in range(0, len(pcm), 32_000):
            yield pcm[index:index + 32_000]

    async def transcribe(pcm: bytes) -> str:
        text = ""
        async for event in SarvamSTT().stream(frames(pcm), language="en"):
            if event.kind == "final":
                text = event.text
        return text

    results: list[dict[str, Any]] = []

    started = time.perf_counter()
    try:
        extraction = asyncio.run(AnthropicLLMExtractor().extract(ExtractionRequest(
            transcript=ADAPTER_PHRASE, language="en", patient_id="P1", turn_id="T-VERIFY", incident_revision=1)))
        results.append({"provider": "anthropic", "check": "adapter.extract", "status": "ok",
                        "latency_ms": round((time.perf_counter() - started) * 1000),
                        "observations": len(extraction.observations), "dropped_outside_vocabulary": extraction.dropped})
    except CoreError as exc:
        results.append({"provider": "anthropic", "check": "adapter.extract", "status": "error",
                        "latency_ms": round((time.perf_counter() - started) * 1000), **_adapter_error(exc)})

    pcm = b""
    started = time.perf_counter()
    try:
        pcm = asyncio.run(collect_tts())
        results.append({"provider": "sarvam", "check": "adapter.tts", "status": "ok",
                        "latency_ms": round((time.perf_counter() - started) * 1000), "pcm_bytes": len(pcm)})
    except CoreError as exc:
        results.append({"provider": "sarvam", "check": "adapter.tts", "status": "error",
                        "latency_ms": round((time.perf_counter() - started) * 1000), **_adapter_error(exc)})

    if pcm:
        started = time.perf_counter()
        try:
            transcript = asyncio.run(transcribe(pcm))
            results.append({"provider": "sarvam", "check": "adapter.stt_roundtrip", "status": "ok",
                            "latency_ms": round((time.perf_counter() - started) * 1000),
                            "transcript": transcript[:200], "input_phrase": ADAPTER_PHRASE})
        except CoreError as exc:
            results.append({"provider": "sarvam", "check": "adapter.stt_roundtrip", "status": "error",
                            "latency_ms": round((time.perf_counter() - started) * 1000), **_adapter_error(exc)})
    else:
        results.append({"provider": "sarvam", "check": "adapter.stt_roundtrip", "status": "skipped",
                        "detail": "no TTS audio to transcribe"})
    return results


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--stt-audio", help="optional audio sample path for the minimal STT check")
    parser.add_argument("--adapters", action="store_true", help="also run the production adapter checks (live)")
    args = parser.parse_args(argv)

    env = load_env()
    checks = [check_anthropic(env), check_sarvam_tts(env), check_sarvam_stt(env, args.stt_audio)]
    if args.adapters:
        checks.extend(run_adapter_checks(env))
    report = {"generated_on": dt.date.today().isoformat(), "checks": checks}
    sys.stdout.write(json.dumps(report, indent=2) + "\n")
    failed = [c for c in checks if c["status"] not in (OK, SKIPPED, "ok", "skipped")]
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
