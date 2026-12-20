"""Capability evidence from hospital-specific authoritative sources, with strict verification.

Local only. Every row written here must pass all of these checks:
  - the hospital id exists in the 779-row directory;
  - identity is verified with confidence "high" (unique entity code, exact name, no review flag);
  - the capability code is in config/v2/capabilities.yaml and the value is documented_in_source;
  - a quote is present, is at most 300 characters, and occurs verbatim in the saved snapshot;
  - the source is registered with its sha256, a retrieval date, and a robots/terms check.

Absence is never written. "listed = false", "not_listed", "unknown" and "not_documented"
produce no row. Coverage records these hospitals as checked_no_documented_evidence, not absent.

Sources:
  1. CMCHIS empanelment (TPA list, local copy, licence unresolved). Specialty flags only,
     mapped through config/v2/aliases.yaml. Flags with confirm_abbreviation: true are skipped.
  2. Optional web snapshots listed in data/statewide/enriched/web_evidence_input.json. Each
     source needs robots_checked and terms_checked set to true before any row is accepted.
     The file is git-ignored; if it is absent, no web rows are written.

Run order (deterministic rebuild):
  .venv/Scripts/python.exe -I scripts/v2/enrich_hospitals.py
  .venv/Scripts/python.exe -I scripts/v2/load_enrichment_overlay.py   (rebuilds overlay from scratch)
  .venv/Scripts/python.exe -I scripts/v2/enrich_sources_web.py

Inputs:  data/statewide/raw/ (local, git-ignored)
Outputs: data/statewide/enriched/ (local, git-ignored)
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
import sqlite3
import sys
from collections import Counter
from datetime import date
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RAW = ROOT / "data" / "statewide" / "raw"
ENRICHED = ROOT / "data" / "statewide" / "enriched"
WEB_RAW = RAW / "downloads-2026-12-20" / "web"
DIRECTORY = RAW / "downloads-2026-12-20" / "Tamil_Nadu_Trauma_Care_Hospitals.csv"
TPA_CSV = RAW / "tpa-hospitals-2026-12-19.csv"
WEB_INPUT = ENRICHED / "web_evidence_input.json"
CAP_YAML = ROOT / "config" / "v2" / "capabilities.yaml"
ALIAS_YAML = ROOT / "config" / "v2" / "aliases.yaml"
EVIDENCE_OUT = ENRICHED / "Capability_Evidence_Web.csv"
COVERAGE_OUT = ENRICHED / "Web_Capability_Coverage.csv"
STATS_OUT = ENRICHED / "Web_Capability_Stats.json"
REGISTRY = ENRICHED / "Source_Registry.csv"
OVERLAY = ENRICHED / "overlay.sqlite"

CMCHIS_SOURCE_ID = "CMCHIS_TPA_EMPANELMENT_2026_12_19"
CMCHIS_URL = "https://cmchistn.com/empanelment"
CMCHIS_RETRIEVED = "2026-12-19"
LICENCE_UNRESOLVED = "permission_unresolved_local_only"

VALUE = "documented_in_source"
STATUS_SCHEME = "scheme_listed"
STATUS_WEB = "web_documented"
MAX_QUOTE = 300
FORBIDDEN_VALUES = {"", "absent", "not_documented", "not_listed", "unknown", "false", "no"}
NON_HOSPITAL_WORDS = ("IMAGING", "DIAGNOSTIC", "LABORATOR", "PATHOLOG", "SCAN")
EVIDENCE_COLUMNS = [
    "hospital_id",
    "capability_code",
    "value",
    "status",
    "source_id",
    "source_url",
    "retrieved_on",
    "quote",
    "identity_basis",
    "identity_confidence",
    "snapshot_sha256",
    "note",
]
COVERAGE_COLUMNS = [
    "hospital_id",
    "hospital_name",
    "district",
    "ownership",
    "trauma_priority",
    "coverage_status",
    "documented_rows",
    "web_sources_checked",
    "identity_status",
]


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):  # noqa: ARG002
        if tag in ("script", "style"):
            self._skip += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def normalise_text(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip().casefold()


def snapshot_text(path: Path) -> str:
    raw = path.read_text(encoding="utf-8", errors="replace")
    if path.suffix.lower() in (".html", ".htm"):
        parser = _TextExtractor()
        parser.feed(raw)
        return " ".join(parser.parts)
    return raw


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_capabilities(path: Path) -> dict[str, str]:
    """Map capability code -> category, from config/v2/capabilities.yaml."""
    cats: dict[str, str] = {}
    code = None
    for line in path.read_text(encoding="utf-8").splitlines():
        m = re.match(r"^\s*- code:\s*([a-z][a-z0-9_]{0,63})\s*$", line)
        if m:
            code = m.group(1)
            continue
        m = re.match(r"^\s*category:\s*(\w+)\s*$", line)
        if m and code:
            cats[code] = m.group(1)
            code = None
    return cats


def load_scheme_aliases(path: Path) -> list[tuple[str, str | None, bool]]:
    """(source_flag, target or None, confirm_abbreviation) from config/v2/aliases.yaml."""
    out = []
    pattern = re.compile(
        r"\{source_flag: (\w+), target: (\w+|null), .*?confirm_abbreviation: (true|false)\}"
    )
    for line in path.read_text(encoding="utf-8").splitlines():
        m = pattern.search(line)
        if m:
            target = None if m.group(2) == "null" else m.group(2)
            out.append((m.group(1), target, m.group(3) == "true"))
    return out


def _load_rows(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def cmchis_identity(h: dict, tpa_by_code: dict[str, list[dict]]) -> tuple[dict | None, str]:
    """Identity for the CMCHIS link. High confidence only: unique entity code and exact name."""
    code = h.get("cmchis_entity_code", "").strip()
    if not code:
        return None, "no_entity_code"
    if h.get("identity_review_required", "").strip().lower() == "true":
        return None, "identity_review_required"
    name_up = h["hospital_name"].upper()
    if any(word in name_up for word in NON_HOSPITAL_WORDS):
        return None, "non_hospital_name"
    recs = tpa_by_code.get(code, [])
    if not recs:
        return None, "entity_code_not_in_source"
    if len(recs) > 1:
        return None, "entity_code_not_unique"
    rec = recs[0]
    if normalise_text(rec["hospital_name"]) != normalise_text(h.get("cmchis_name_raw", "")):
        return None, "name_mismatch"
    return rec, "entity_code_and_exact_name"


def _verify_quote(quote: str, text: str) -> bool:
    if not quote or len(quote) > MAX_QUOTE:
        return False
    return normalise_text(quote) in normalise_text(text)


def cmchis_record_quote(full_text: str, code: str, name: str) -> str | None:
    """Exact text of the record key (entity code, then printed name) from the TPA file.

    Records span lines, so the quote is located in the full text. It must occur exactly once.
    """
    needle = f",{code},"
    if full_text.count(needle) != 1:
        return None
    start = full_text.index(needle) + 1
    j = start + len(code) + 1
    if full_text[j] == '"':
        end = full_text.index('"', j + 1) + 1
    else:
        end = min(
            (k for k in (full_text.find(",", j), full_text.find("\n", j), full_text.find("\r", j)) if k != -1),
            default=len(full_text),
        )
    quote = full_text[start:end]
    if name.replace('"', "") not in quote.replace('"', ""):
        return None
    return quote


def build_cmchis_rows(
    directory: list[dict], tpa_rows: list[dict], full_text: str, vocab: dict, aliases: list
) -> tuple[list[dict], dict, dict[str, str]]:
    """Return (evidence rows, identity counters, hospital_id -> identity status)."""
    tpa_by_code: dict[str, list[dict]] = {}
    for rec in tpa_rows:
        tpa_by_code.setdefault(rec["entity_code"], []).append(rec)
    usable = [(flag, target) for flag, target, confirm in aliases if target and not confirm]
    counters: Counter = Counter()
    rows: list[dict] = []
    identity_status: dict[str, str] = {}
    tpa_sha = sha256_file(TPA_CSV)
    for h in directory:
        hid = h["hospital_id"]
        rec, reason = cmchis_identity(h, tpa_by_code)
        identity_status[hid] = reason
        counters[f"identity_{reason}"] += 1
        if rec is None:
            continue
        code = rec["entity_code"]
        quote = cmchis_record_quote(full_text, code, rec["hospital_name"])
        if quote is None or not _verify_quote(quote, full_text):
            counters["quote_not_unique_or_not_verified"] += 1
            identity_status[hid] = "quote_not_unique_or_not_verified"
            continue
        for flag, target in usable:
            if target not in vocab or vocab[target] != "specialty":
                counters["target_not_specialty_skipped"] += 1
                continue
            directory_flag = h.get("scheme_" + flag, "")
            source_flag = rec.get(flag, "")
            if directory_flag != "listed":
                continue  # not_listed / unknown: no row, never absence
            if source_flag != "true":
                counters["flag_disagreement_skipped"] += 1
                continue
            rows.append(
                {
                    "hospital_id": hid,
                    "capability_code": target,
                    "value": VALUE,
                    "status": STATUS_SCHEME,
                    "source_id": CMCHIS_SOURCE_ID,
                    "source_url": CMCHIS_URL,
                    "retrieved_on": CMCHIS_RETRIEVED,
                    "quote": quote,
                    "identity_basis": "entity_code_and_exact_name",
                    "identity_confidence": "high",
                    "snapshot_sha256": tpa_sha,
                    "note": f"CMCHIS scheme specialty cell '{flag}' = true in the TPA record for this "
                    "entity; empanelment listing, not evidence of current operation",
                }
            )
    return rows, dict(counters), identity_status


def load_web_input(
    path: Path, dir_ids: set[str], vocab: dict
) -> tuple[list[dict], list[dict], dict]:
    """Return (evidence rows, source registry rows, checks per hospital) from the web input."""
    stats: Counter = Counter()
    if not path.exists():
        return [], [], {"input_present": False, "rejected": {}, "accepted_rows": 0}
    data = json.loads(path.read_text(encoding="utf-8"))
    sources: dict[str, dict] = {}
    registry_rows: list[dict] = []
    texts: dict[str, str] = {}
    for src in data.get("sources", []):
        sid = src.get("source_id", "")
        if not sid.startswith("WEB_"):
            stats["source_id_not_web_prefixed"] += 1
            continue
        if not (src.get("robots_checked") is True and src.get("terms_checked") is True):
            stats["source_without_robots_and_terms_check"] += 1
            continue
        if not str(src.get("url", "")).startswith("https://"):
            stats["source_url_not_https"] += 1
            continue
        try:
            date.fromisoformat(src.get("retrieved_on", ""))
        except ValueError:
            stats["source_bad_retrieved_on"] += 1
            continue
        snap = WEB_RAW / src.get("snapshot_file", "")
        if not snap.is_file():
            stats["source_snapshot_missing"] += 1
            continue
        sources[sid] = src
        texts[sid] = snapshot_text(snap)
        registry_rows.append(
            {
                "source_id": sid,
                "file": snap.name,
                "sha256": sha256_file(snap),
                "bytes": snap.stat().st_size,
                "licence_status": src.get("licence_status", "UNKNOWN"),
                "use_in_this_run": "web_snapshot_hospital_evidence",
            }
        )
    rows: list[dict] = []
    checks: Counter = Counter()
    for entry in data.get("rows", []):
        hid = entry.get("hospital_id", "")
        code = entry.get("capability_code", "")
        sid = entry.get("source_id", "")
        quote = entry.get("quote", "") or ""
        value = str(entry.get("value", VALUE)).strip()
        reason = None
        if hid not in dir_ids:
            reason = "hospital_not_in_directory"
        elif sid not in sources:
            reason = "source_not_registered_or_unchecked"
        elif code not in vocab:
            reason = "capability_not_in_vocabulary"
        elif value.lower() in FORBIDDEN_VALUES or value != VALUE:
            reason = "value_not_documented_in_source"
        elif entry.get("identity_confidence") != "high":
            reason = "identity_not_high_confidence"
        elif not str(entry.get("identity_basis", "")).strip():
            reason = "identity_basis_missing"
        elif not quote.strip():
            reason = "quote_missing"
        elif len(quote) > MAX_QUOTE:
            reason = "quote_too_long"
        elif not _verify_quote(quote, texts[sid]):
            reason = "quote_not_in_snapshot"
        if reason:
            checks[reason] += 1
            continue
        src = sources[sid]
        rows.append(
            {
                "hospital_id": hid,
                "capability_code": code,
                "value": VALUE,
                "status": STATUS_WEB,
                "source_id": sid,
                "source_url": src["url"],
                "retrieved_on": src["retrieved_on"],
                "quote": quote,
                "identity_basis": entry["identity_basis"],
                "identity_confidence": "high",
                "snapshot_sha256": next(
                    r["sha256"] for r in registry_rows if r["source_id"] == sid
                ),
                "note": str(entry.get("note", ""))[:200],
            }
        )
    checked_pairs = []
    for c in data.get("checked", []):
        hid, sid = c.get("hospital_id", ""), c.get("source_id", "")
        if hid in dir_ids and sid in sources:
            checked_pairs.append((hid, sid))
        else:
            checks["checked_entry_rejected"] += 1
    stats.update(checks)
    return rows, registry_rows, {
        "input_present": True,
        "rejected": dict(stats),
        "accepted_rows": len(rows),
        "checked_pairs": sorted(set(checked_pairs)),
    }


def write_csv(path: Path, cols: list[str], rows: list[dict]) -> None:
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def write_overlay(db: Path, rows: list[dict], coverage: list[dict], registry_rows: list[dict]) -> None:
    con = sqlite3.connect(db)
    try:
        con.executescript(
            """
            CREATE TABLE IF NOT EXISTS capability_evidence_web (
                evidence_seq INTEGER PRIMARY KEY,
                hospital_id TEXT NOT NULL,
                capability_code TEXT NOT NULL,
                value TEXT NOT NULL,
                status TEXT NOT NULL,
                source_id TEXT NOT NULL,
                source_url TEXT NOT NULL,
                retrieved_on TEXT NOT NULL,
                quote TEXT NOT NULL,
                identity_basis TEXT NOT NULL,
                identity_confidence TEXT NOT NULL,
                snapshot_sha256 TEXT NOT NULL,
                note TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS ix_capability_evidence_web_hospital
                ON capability_evidence_web (hospital_id);
            CREATE TABLE IF NOT EXISTS capability_coverage_web (
                hospital_id TEXT PRIMARY KEY,
                coverage_status TEXT NOT NULL,
                documented_rows INTEGER NOT NULL,
                web_sources_checked INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS source_registry (
                source_id TEXT PRIMARY KEY,
                file TEXT NOT NULL,
                sha256 TEXT NOT NULL,
                bytes INTEGER NOT NULL,
                licence_status TEXT NOT NULL,
                use_in_this_run TEXT NOT NULL
            );
            """
        )
        con.execute("DELETE FROM capability_evidence_web")
        con.execute("DELETE FROM capability_coverage_web")
        con.executemany(
            "INSERT INTO capability_evidence_web (hospital_id, capability_code, value, status, "
            "source_id, source_url, retrieved_on, quote, identity_basis, identity_confidence, "
            "snapshot_sha256, note) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            [tuple(r[c] for c in EVIDENCE_COLUMNS) for r in rows],
        )
        con.executemany(
            "INSERT INTO capability_coverage_web (hospital_id, coverage_status, documented_rows, "
            "web_sources_checked) VALUES (?,?,?,?)",
            [
                (r["hospital_id"], r["coverage_status"], r["documented_rows"], r["web_sources_checked"])
                for r in coverage
            ],
        )
        con.executemany(
            "INSERT OR REPLACE INTO source_registry (source_id, file, sha256, bytes, licence_status, "
            "use_in_this_run) VALUES (?,?,?,?,?,?)",
            [
                (r["source_id"], r["file"], r["sha256"], r["bytes"], r["licence_status"], r["use_in_this_run"])
                for r in registry_rows
            ],
        )
        con.commit()
    finally:
        con.close()


def update_registry_csv(path: Path, registry_rows: list[dict]) -> None:
    """Replace any previous web/CMCHIS registry rows, keep the rest in order."""
    cols = ["source_id", "file", "sha256", "bytes", "licence_status", "use_in_this_run"]
    existing = _load_rows(path) if path.exists() else []
    ours = {r["source_id"] for r in registry_rows}
    kept = [
        r
        for r in existing
        if r["source_id"] not in ours
        and not r["source_id"].startswith("CMCHIS_TPA")
        and not r["source_id"].startswith("WEB_")
    ]
    write_csv(path, cols, kept + sorted(registry_rows, key=lambda r: r["source_id"]))


def run(directory_path: Path = DIRECTORY, write_outputs: bool = True) -> dict:
    vocab = load_capabilities(CAP_YAML)
    aliases = load_scheme_aliases(ALIAS_YAML)
    directory = _load_rows(directory_path)
    dir_ids = {h["hospital_id"] for h in directory}
    tpa_rows = _load_rows(TPA_CSV)

    full_text = TPA_CSV.read_text(encoding="utf-8-sig")
    cmchis_rows, cmchis_stats, identity_status = build_cmchis_rows(
        directory, tpa_rows, full_text, vocab, aliases
    )
    web_rows, web_registry, web_stats = load_web_input(WEB_INPUT, dir_ids, vocab)
    evidence = sorted(
        cmchis_rows + web_rows, key=lambda r: (r["hospital_id"], r["capability_code"], r["source_id"])
    )
    registry_rows = [
        {
            "source_id": CMCHIS_SOURCE_ID,
            "file": TPA_CSV.name,
            "sha256": sha256_file(TPA_CSV),
            "bytes": TPA_CSV.stat().st_size,
            "licence_status": LICENCE_UNRESOLVED,
            "use_in_this_run": "scheme_specialty_flags_hospital_evidence",
        }
    ] + web_registry

    doc_counts = Counter(r["hospital_id"] for r in evidence)
    web_checked = Counter(hid for hid, _ in web_stats.get("checked_pairs", []))
    coverage = []
    for h in sorted(directory, key=lambda r: r["hospital_id"]):
        hid = h["hospital_id"]
        # Trauma priority: TAEI emergency-centre listing first, then government ownership.
        # nk48_level is populated for almost every row, so it cannot be used to prioritise.
        if h.get("taei_level", "").strip():
            priority = "taei_listed"
        elif h.get("ownership", "").strip() == "government":
            priority = "government"
        else:
            priority = "other"
        checked = identity_status.get(hid) == "entity_code_and_exact_name" or web_checked[hid] > 0
        if doc_counts[hid]:
            status = "documented_evidence"
        elif checked:
            status = "checked_no_documented_evidence"
        else:
            status = "not_checked"
        coverage.append(
            {
                "hospital_id": hid,
                "hospital_name": h["hospital_name"],
                "district": h["district"],
                "ownership": h["ownership"],
                "trauma_priority": priority,
                "coverage_status": status,
                "documented_rows": doc_counts[hid],
                "web_sources_checked": web_checked[hid],
                "identity_status": identity_status.get(hid, ""),
            }
        )
    summary = {
        "directory_rows": len(directory),
        "evidence_rows": len(evidence),
        "evidence_rows_by_source": dict(Counter(r["source_id"] for r in evidence)),
        "hospitals_with_documented_evidence": sum(1 for c in coverage if c["coverage_status"] == "documented_evidence"),
        "hospitals_checked_no_documented_evidence": sum(
            1 for c in coverage if c["coverage_status"] == "checked_no_documented_evidence"
        ),
        "hospitals_not_checked": sum(1 for c in coverage if c["coverage_status"] == "not_checked"),
        "taei_listed_documented": sum(
            1 for c in coverage if c["coverage_status"] == "documented_evidence" and c["trauma_priority"] == "taei_listed"
        ),
        "taei_listed_total": sum(1 for c in coverage if c["trauma_priority"] == "taei_listed"),
        "cmchis_identity": cmchis_stats,
        "web_input": {k: v for k, v in web_stats.items() if k != "checked_pairs"},
    }
    if write_outputs:
        ENRICHED.mkdir(parents=True, exist_ok=True)
        write_csv(EVIDENCE_OUT, EVIDENCE_COLUMNS, evidence)
        write_csv(COVERAGE_OUT, COVERAGE_COLUMNS, coverage)
        update_registry_csv(REGISTRY, registry_rows)
        STATS_OUT.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        if OVERLAY.exists():
            write_overlay(OVERLAY, evidence, coverage, registry_rows)
    return summary


def main() -> None:
    summary = run()
    print(json.dumps(summary, indent=2, sort_keys=True))


if __name__ == "__main__":
    sys.exit(main())
