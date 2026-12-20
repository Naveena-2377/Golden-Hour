"""Live end-to-end voice check, Tamil and English (WS3). Owner: M1.

For each language: synthetic speech in (Sarvam TTS makes the input audio, so no recording is needed),
then the production LiveVoiceService with the real adapters: Sarvam STT -> transcript.final, Anthropic
Haiku -> observation.proposed inside the vocabulary, and Sarvam TTS plus text out in the same language.
Prints one JSON report with pass or fail per language. Keys are read from .env and never printed.
Input audio is held in memory only. Nothing is written to disk.

Usage:
  ./.venv/Scripts/python.exe scripts/v2/verify_voice_live.py
Opt-in live check. Not part of the test suite.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import time
import uuid
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from dotenv import dotenv_values  # noqa: E402

# Synthetic input sentences. Tamil: "I have difficulty breathing." English: same meaning.
CASES = (
    ("en", "I have difficulty breathing."),
    ("ta", "எனக்கு மூச்சு விட கஷ்டமாக இருக்கிறது."),
)


def _load_env() -> None:
    """Load .env into the process only. Values are never printed."""
    env_path = ROOT / ".env"
    if env_path.exists():
        for name, value in dotenv_values(env_path).items():
            if value:
                os.environ.setdefault(name, value)
    os.environ["ENABLE_REAL_LLM"] = "true"
    os.environ["ENABLE_REAL_VOICE"] = "true"


def _is_tamil(text: str) -> bool:
    return any("\u0b80" <= ch <= "\u0bff" for ch in text)


async def _speech_in(language: str, phrase: str) -> bytes:
    from core_v2.providers import SarvamTTS

    return b"".join([chunk async for chunk in SarvamTTS().synthesize(phrase, language=language)])


async def _run_case(language: str, phrase: str) -> dict[str, Any]:
    from core_v2.providers import LiveVoiceService

    started = time.perf_counter()
    report: dict[str, Any] = {"language": language, "input_phrase": phrase, "status": "fail", "checks": {}}
    try:
        pcm = await _speech_in(language, phrase)
    except Exception as exc:  # noqa: BLE001 - report the class only
        report["error"] = {"stage": "speech_in_tts", "error_class": type(exc).__name__,
                           "code": getattr(exc, "code", None)}
        return report
    report["speech_in_bytes"] = len(pcm)

    service = LiveVoiceService()
    session = await service.open_session({"language": language, "incident_id": str(uuid.uuid4())})
    session.expected_client_sequence += 1  # session.start used sequence 0
    seen: list[Any] = []

    async def consume() -> None:
        async for item in service.events(session):
            seen.append(item)

    consumer = asyncio.create_task(consume())

    def envelope(kind: str, payload: dict, turn: str | None = None, revision: int | None = 1) -> dict:
        return {"protocol_version": "2.0", "type": kind, "session_id": session.session_id, "turn_id": turn,
                "incident_revision": revision, "sequence": session.expected_client_sequence,
                "timestamp": "2026-12-20T10:00:00Z", "payload": payload}

    await service.handle_event(session, envelope(
        "context.update", {"incident": {"patients": [{"patient_id": "P1"}]}}, revision=1))
    turn = "T-VERIFY-1"
    await service.handle_event(session, envelope(
        "audio.start", {"format": "pcm_s16le", "sample_rate_hz": 16000, "channels": 1}, turn))
    for index in range(0, len(pcm), 32_000):
        await service.handle_audio(session, pcm[index:index + 32_000])
    await service.handle_event(session, envelope("audio.commit", {}, turn))
    while session.tasks:
        await asyncio.sleep(0.05)
    await service.close_session(session, "client_ended")
    await consumer
    del pcm

    transcript = next((i["payload"]["text"] for i in seen if isinstance(i, dict)
                       and i["type"] == "transcript.final"), "")
    proposals = [o for i in seen if isinstance(i, dict) and i["type"] == "observation.proposed"
                 for o in i["payload"]["observations"]]
    codes = [o["code"] for o in proposals]
    assistant = next((i["payload"]["text"] for i in seen if isinstance(i, dict)
                      and i["type"] == "assistant.text.final"), "")
    speech_out = sum(len(i) for i in seen if isinstance(i, (bytes, bytearray)))
    errors = [i["payload"]["error"]["code"] for i in seen if isinstance(i, dict) and i["type"] == "error"]
    report.update({
        "stt_transcript": transcript,
        "observation_codes": codes,
        "assistant_text_out": assistant,
        "speech_out_bytes": speech_out,
        "error_codes": errors,
        "latency_ms": round((time.perf_counter() - started) * 1000),
    })
    want_script = _is_tamil if language == "ta" else (lambda text: not _is_tamil(text))
    report["checks"] = {
        "transcript_non_empty": bool(transcript.strip()),
        "breathing_difficulty_proposed": "breathing_difficulty" in codes,
        "proposals_status_reported": bool(proposals) and all(o["status"] == "reported" for o in proposals),
        "text_out_in_language": bool(assistant) and want_script(assistant),
        "speech_out_in_language": speech_out > 0,
        "no_error_events": not errors,
    }
    report["status"] = "pass" if all(report["checks"].values()) else "fail"
    return report


async def main() -> int:
    results = []
    for language, phrase in CASES:
        results.append(await _run_case(language, phrase))
    text = json.dumps({"checks": results}, ensure_ascii=False, indent=2) + "\n"
    sys.stdout.buffer.write(text.encode("utf-8"))

    return 0 if all(r["status"] == "pass" for r in results) else 1


if __name__ == "__main__":
    _load_env()
    sys.exit(asyncio.run(main()))
