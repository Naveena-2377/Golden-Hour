"""Synthetic voice round trip: Sarvam TTS, then Sarvam STT on the same audio. Owner: M1.

Uses synthetic audio made by our own TTS, not recorded speech. For each fixed sentence (Tamil, Tanglish,
English) it: (a) asks Sarvam TTS for 16 kHz linear16 audio, (b) saves the audio as WAV under
data/voice_samples/ (git-ignored), (c) sends that audio to Sarvam STT, and (d) compares the transcript with
the input text using a rough normalised character similarity. Prints one JSON report to stdout.

The key is read from .env inside Python and is never printed, logged or written. Response bodies are not
printed either; only statuses and transcripts are reported.

Usage:
  ./.venv/Scripts/python.exe scripts/v2/voice_roundtrip.py
"""
from __future__ import annotations

import base64
import datetime as dt
import difflib
import io
import json
import re
import sys
import unicodedata
import wave
from pathlib import Path
from typing import Any

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]
ENV_PATH = ROOT / ".env"
SAMPLES_DIR = ROOT / "data" / "voice_samples"

SARVAM_TTS_URL = "https://api.sarvam.ai/text-to-speech"
SARVAM_STT_URL = "https://api.sarvam.ai/speech-to-text"
TIMEOUT = httpx.Timeout(60.0, connect=10.0)
SAMPLE_RATE_HZ = 16000

# language: report label. tts/stt codes follow core_v2/providers/tts.py (Tanglish uses the en-IN voice).
CASES: list[dict[str, str]] = [
    {"language": "ta", "code": "ta-IN",
     "text": "ஒரு பைக் விபத்து, நபர் மயக்கத்தில் இருக்கிறார்"},
    {"language": "tanglish", "code": "en-IN",
     "text": "Oru bike accident, aalu mayakkathula irukkaar"},
    {"language": "en", "code": "en-IN",
     "text": "A bike accident, the person is unconscious"},
]


def load_key() -> str:
    """Read SARVAM_API_KEY from .env inside Python. The value is returned to the caller and never printed."""
    if not ENV_PATH.exists():
        return ""
    return (dotenv_values(ENV_PATH).get("SARVAM_API_KEY") or "").strip()


def load_model(name: str, default: str) -> str:
    return (dotenv_values(ENV_PATH).get(name) or "").strip() or default


def pcm_to_wav(pcm: bytes) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(SAMPLE_RATE_HZ)
        handle.writeframes(pcm)
    return buffer.getvalue()


def normalise(text: str) -> str:
    """NFC, lowercase, drop punctuation and symbols (keeps Tamil vowel signs), collapse spaces."""
    text = unicodedata.normalize("NFC", text).lower()
    text = "".join(ch for ch in text if not unicodedata.category(ch).startswith(("P", "S")))
    return re.sub(r"\s+", " ", text).strip()


def similarity(expected: str, actual: str) -> float:
    """Rough check only: difflib ratio over normalised strings. Not a WER or clinical accuracy measure."""
    return round(difflib.SequenceMatcher(None, normalise(expected), normalise(actual)).ratio(), 3)


def synthesize(key: str, model: str, case: dict[str, str]) -> dict[str, Any]:
    headers = {"api-subscription-key": key, "content-type": "application/json"}
    body = {"text": case["text"], "language_code": case["code"], "model": model,
            "output_audio_codec": "linear16", "speech_sample_rate": SAMPLE_RATE_HZ}
    try:
        with httpx.Client(timeout=TIMEOUT) as client:
            response = client.post(SARVAM_TTS_URL, headers=headers, json=body)
    except httpx.HTTPError as exc:
        return {"status": "network_error", "http_status": None, "error": type(exc).__name__, "audio": None}
    if response.status_code != 200:
        return {"status": "http_error", "http_status": response.status_code, "audio": None}
    try:
        audio = base64.b64decode(response.json().get("audios", [])[0])
    except (ValueError, KeyError, IndexError, TypeError):
        return {"status": "bad_response", "http_status": 200, "audio": None}
    if audio[:4] == b"RIFF" and audio[8:12] == b"WAVE":
        index = audio.find(b"data")
        audio = audio[index + 8:] if index >= 0 else b""
    audio = audio[: len(audio) - len(audio) % 2]
    if not audio:
        return {"status": "bad_response", "http_status": 200, "audio": None}
    return {"status": "ok", "http_status": 200, "audio": audio}


def transcribe(key: str, model: str, pcm: bytes, wav: bytes, code: str, fmt: str) -> dict[str, Any]:
    """fmt 'adapter': the request shape used by core_v2/providers/stt.py (raw pcm_s16le body).
    fmt 'wav': a WAV file upload with language_code, the usual multipart form for a file."""
    headers = {"api-subscription-key": key}
    if fmt == "adapter":
        data: dict[str, str] = {"model": model, "input_audio_codec": "pcm_s16le"}
        files = {"file": ("turn.pcm", pcm, "application/octet-stream")}
    else:
        data = {"model": model, "language_code": code}
        files = {"file": ("sample.wav", wav, "audio/wav")}
    try:
        with httpx.Client(timeout=TIMEOUT) as client:
            response = client.post(SARVAM_STT_URL, headers=headers, data=data, files=files)
    except httpx.HTTPError as exc:
        return {"format": fmt, "status": "network_error", "http_status": None, "error": type(exc).__name__}
    attempt: dict[str, Any] = {"format": fmt, "http_status": response.status_code}
    if response.status_code != 200:
        return {**attempt, "status": "http_error"}
    try:
        transcript = response.json().get("transcript")
    except ValueError:
        return {**attempt, "status": "bad_response"}
    if not isinstance(transcript, str):
        return {**attempt, "status": "bad_response"}
    return {**attempt, "status": "ok", "transcript": transcript}


def run_case(key: str, tts_model: str, stt_model: str, case: dict[str, str]) -> dict[str, Any]:
    report: dict[str, Any] = {"language": case["language"], "input_text": case["text"],
                              "language_code": case["code"]}
    tts = synthesize(key, tts_model, case)
    report["tts"] = {"status": tts["status"], "http_status": tts["http_status"]}
    if tts.get("error"):
        report["tts"]["error"] = tts["error"]
    if tts["audio"] is None:
        report["stt"] = {"status": "skipped", "reason": "no tts audio"}
        return report
    audio = tts["audio"]
    wav = pcm_to_wav(audio)
    SAMPLES_DIR.mkdir(parents=True, exist_ok=True)
    sample_path = SAMPLES_DIR / f"{case['language']}_synthetic.wav"
    sample_path.write_bytes(wav)
    report["tts"]["audio_bytes"] = len(audio)
    report["tts"]["duration_s"] = round(len(audio) / (2 * SAMPLE_RATE_HZ), 2)
    report["tts"]["saved_to"] = str(sample_path.relative_to(ROOT)).replace("\\", "/")

    # Try the adapter's request shape first. Fall back to a standard WAV upload if it is rejected.
    attempts = []
    chosen: dict[str, Any] | None = None
    for fmt in ("adapter", "wav"):
        result = transcribe(key, stt_model, audio, wav, case["code"], fmt)
        attempts.append({k: v for k, v in result.items() if k != "transcript"})
        if result["status"] == "ok":
            chosen = result
            break
    if chosen is None:
        report["stt"] = {"status": "failed", "attempts": attempts}
        return report
    report["stt"] = {"status": "ok", "http_status": chosen["http_status"], "format_used": chosen["format"],
                     "attempts": attempts, "transcript": chosen["transcript"],
                     "similarity": similarity(case["text"], chosen["transcript"])}
    return report


def main() -> int:
    key = load_key()
    if not key:
        sys.stdout.write(json.dumps({"error": "key missing"}, indent=2) + "\n")
        return 1
    tts_model = load_model("SARVAM_TTS_MODEL", "bulbul:v4-flash")
    stt_model = load_model("SARVAM_STT_MODEL", "saaras:v4")
    samples = [run_case(key, tts_model, stt_model, case) for case in CASES]
    report = {
        "generated_on": dt.date.today().isoformat(),
        "audio": "synthetic (Sarvam TTS output), not recorded speech",
        "similarity": "rough normalised difflib ratio, not a clinical accuracy measure",
        "tts_model": tts_model, "stt_model": stt_model,
        "samples": samples,
    }
    sys.stdout.buffer.write((json.dumps(report, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    ok =all(s["tts"]["status"] == "ok" and s.get("stt", {}).get("status") == "ok" for s in samples)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
