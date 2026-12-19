"""Check English/Tamil i18n key parity and non-empty translations.

M1-07b: en.json and ta.json must have identical keys; content keys (those not
starting with ``_``) must be non-empty strings in both files. Exits non-zero
with a clear report when a key is missing, extra, blank, or non-string.

Usage:
    python scripts/check_i18n.py [en_path] [ta_path]
Defaults: config/i18n/en.json and config/i18n/ta.json.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_EN = ROOT / "config" / "i18n" / "en.json"
DEFAULT_TA = ROOT / "config" / "i18n" / "ta.json"


def load_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ValueError(f"cannot read {path}: {exc}") from exc
    if not isinstance(data, dict):
        raise TypeError(f"{path} must contain a JSON object")
    return data


def check_i18n(en_path: Path = DEFAULT_EN, ta_path: Path = DEFAULT_TA) -> list[str]:
    """Return a list of human-readable parity problems (empty means OK)."""
    problems: list[str] = []
    try:
        en = load_json(en_path)
    except (TypeError, ValueError) as exc:
        return [str(exc)]
    try:
        ta = load_json(ta_path)
    except (TypeError, ValueError) as exc:
        return [str(exc)]

    en_content = {key for key in en if not key.startswith("_")}
    ta_content = {key for key in ta if not key.startswith("_")}
    for key in sorted(en_content - ta_content):
        problems.append(f"missing in ta: {key}")
    for key in sorted(ta_content - en_content):
        problems.append(f"extra in ta (not in en): {key}")
    for key in sorted(en_content & ta_content):
        for lang, data in (("en", en), ("ta", ta)):
            value = data[key]
            if not isinstance(value, str) or not value.strip():
                problems.append(f"empty or non-string in {lang}: {key}")
    for lang, data in (("en", en), ("ta", ta)):
        status = data.get("_status")
        if status is not None and (not isinstance(status, str) or not status.strip()):
            problems.append(f"empty _status in {lang}")
    return problems


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) > 2:
        print("usage: python scripts/check_i18n.py [en_path] [ta_path]", file=sys.stderr)
        return 2
    en_path = Path(args[0]) if args else DEFAULT_EN
    ta_path = Path(args[1]) if len(args) == 2 else DEFAULT_TA
    problems = check_i18n(en_path, ta_path)
    if problems:
        print("i18n parity check FAILED:")
        for problem in problems:
            print(f"  - {problem}")
        return 1
    en = load_json(en_path)
    content_keys = [key for key in en if not key.startswith("_")]
    print(
        f"i18n parity check OK: {len(content_keys)} content keys match between "
        f"{en_path} and {ta_path}; no empty values"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
