"""Load api/.env into os.environ at backend startup.

Existing environment variables always win (override=False), so shell, Docker and CI values are never
replaced by the file. The path is fixed relative to this package, so it does not depend on the
current working directory. A missing file is not an error.
"""
import os
from pathlib import Path

from dotenv import load_dotenv

ENV_FILE = Path(__file__).resolve().parent / ".env"


SKIP_ENV = "GOLDEN_HOUR_SKIP_DOTENV"  # set to 1 by tests/conftest.py so test runs stay isolated


def load_api_env(path: Path = ENV_FILE) -> bool:
    """Return True when a file was found and read."""
    if os.environ.get(SKIP_ENV, "").strip() == "1":
        return False
    if not path.is_file():
        return False
    load_dotenv(dotenv_path=path, override=False)
    return True
