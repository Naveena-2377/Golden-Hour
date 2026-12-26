import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def _repo_path(env_name: str, default: Path) -> Path:
    raw = os.getenv(env_name, "").strip()
    if not raw:
        return default
    path = Path(raw)
    return path if path.is_absolute() else REPO_ROOT / path


DATABASE_URL = os.getenv("DATABASE_URL", "sqlite:///data/out/golden.db")
JWT_SECRET = os.getenv("JWT_SECRET", "dev-only-change-me")
GAPS_PUBLIC = os.getenv("GAPS_PUBLIC", "true").lower() == "true"
CORS_ORIGINS = [o for o in os.getenv("CORS_ORIGINS", "http://localhost:5173,http://localhost:5174").split(",") if o]
# v1 data locations (real pipeline outputs). Relative values resolve against the repo root.
PACK_DIR = _repo_path("PACK_DIR", REPO_ROOT / "data" / "out" / "packs")
GAPS_DIR = _repo_path("GAPS_DIR", REPO_ROOT / "data" / "out" / "gaps")
# Anonymous case log (POST /v1/events). Separate file from the v2 release database. Created on first write.
CASE_LOG_DB_PATH = _repo_path("CASE_LOG_DB_PATH", REPO_ROOT / "data" / "out" / "case-log.db")
EXCEPTIONS_PATH = _repo_path("EXCEPTIONS_PATH", REPO_ROOT / "web" / "helper" / "public" / "exceptions.json")
