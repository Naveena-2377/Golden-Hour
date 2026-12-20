"""Golden Hour 2.0 backend settings. Owner: M2.

Plain os.environ only. Provider keys are deliberately not read here; the voice and routing adapters
read their own keys when they are wired. Real mode fails fast at startup when DATABASE_URL is missing.
"""
from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SERVICE_MODES = ("mock", "real")
_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off"}


class ConfigError(RuntimeError):
    """Raised at startup when the environment cannot support the requested mode."""


@dataclass(frozen=True)
class V2Settings:
    service_mode: str = "mock"  # direct construction (tests); application startup uses load_settings()
    demo_mode: bool = True
    dataset_version: str = "statewide-001"
    cors_origins: tuple[str, ...] = ("http://localhost:5173",)
    database_url: str | None = None
    voice_max_session_seconds: int = 300
    osrm_url: str | None = None
    hospital_overlay_path: str | None = None  # empty means the enrichment overlay is disabled
    # Local, git-ignored incident state store (WS4). Never committed.
    incident_db_path: str = str(REPO_ROOT / "data" / "out" / "incidents.db")
    # CLINICAL_RULES_APPROVED. False: referral returns ranked candidates only, no primary (decision support).
    clinical_rules_approved: bool = False
    # Real adapters. Off by default. A provider key is required only when its flag is true (api/v2/security.py).
    enable_real_llm: bool = False
    enable_real_voice: bool = False

    @property
    def is_mock(self) -> bool:
        return self.service_mode == "mock"


def _bool(name: str, raw: str) -> bool:
    value = raw.strip().lower()
    if value in _TRUE:
        return True
    if value in _FALSE:
        return False
    raise ConfigError(f"{name} must be true or false")


def _default_database_url(source: Mapping[str, str], dataset_version: str) -> str | None:
    """Local release database for the dataset version, when one has been built. Otherwise None.

    An explicit DATABASE_URL, even a blank one, always wins over this default.
    """
    base_raw = (source.get("DATASET_DIR") or "").strip()
    base = Path(base_raw) if base_raw else REPO_ROOT / "data" / "statewide" / "releases"
    if not base.is_absolute():
        base = REPO_ROOT / base
    candidate = base / dataset_version / "tamil_nadu_hospitals.db"
    return f"sqlite:///{candidate.as_posix()}" if candidate.is_file() else None


def load_settings(env: Mapping[str, str] | None = None) -> V2Settings:
    source = os.environ if env is None else env

    mode = (source.get("SERVICE_MODE") or "real").strip().lower()
    if mode not in SERVICE_MODES:
        raise ConfigError(f"SERVICE_MODE must be one of {', '.join(SERVICE_MODES)}")

    demo = _bool("DEMO_MODE", source.get("DEMO_MODE") or "true")

    dataset_version = (source.get("DATASET_VERSION") or "statewide-001").strip()
    if not dataset_version:
        raise ConfigError("DATASET_VERSION must not be empty")

    origins = tuple(o.strip() for o in (source.get("CORS_ORIGINS") or "http://localhost:5173").split(",") if o.strip())

    if "DATABASE_URL" in source:
        database_url = (source.get("DATABASE_URL") or "").strip() or None
    else:
        database_url = _default_database_url(source, dataset_version)
    if mode == "real" and database_url is None:
        raise ConfigError(
            "DATABASE_URL is required when SERVICE_MODE=real (no local release database found)"
        )

    raw_seconds = (source.get("VOICE_MAX_SESSION_SECONDS") or "300").strip()
    try:
        seconds = int(raw_seconds)
    except ValueError as exc:
        raise ConfigError("VOICE_MAX_SESSION_SECONDS must be an integer") from exc
    if seconds <= 0:
        raise ConfigError("VOICE_MAX_SESSION_SECONDS must be positive")

    osrm_url = (source.get("OSRM_URL") or "").strip() or None
    overlay_raw = (source.get("HOSPITAL_OVERLAY_PATH") or "").strip()
    overlay_path = None
    if overlay_raw:
        overlay = Path(overlay_raw)
        overlay_path = str(overlay if overlay.is_absolute() else REPO_ROOT / overlay)
    incident_raw = (source.get("INCIDENT_DB_PATH") or "").strip() or "data/out/incidents.db"
    incident_path = Path(incident_raw)
    incident_db_path = str(incident_path if incident_path.is_absolute() else REPO_ROOT / incident_path)
    # Referral primary designation stays off until approved clinical rules exist (fail closed). Default false.
    clinical_rules_approved = _bool("CLINICAL_RULES_APPROVED", source.get("CLINICAL_RULES_APPROVED") or "false")
    enable_real_llm = _bool("ENABLE_REAL_LLM", source.get("ENABLE_REAL_LLM") or "false")
    enable_real_voice = _bool("ENABLE_REAL_VOICE", source.get("ENABLE_REAL_VOICE") or "false")

    return V2Settings(
        osrm_url=osrm_url,
        clinical_rules_approved=clinical_rules_approved,
        enable_real_llm=enable_real_llm,
        enable_real_voice=enable_real_voice,
        incident_db_path=incident_db_path,
        service_mode=mode,
        demo_mode=demo,
        dataset_version=dataset_version,
        cors_origins=origins,
        database_url=database_url,
        voice_max_session_seconds=seconds,
        hospital_overlay_path=overlay_path,
    )
