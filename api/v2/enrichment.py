"""Read-only loader for the local hospital enrichment overlay. Owner: M2 (WS1).

The overlay is the SQLite file written by scripts/v2/load_enrichment_overlay.py (git-ignored, local,
redistribution unresolved). Its path comes from HOSPITAL_OVERLAY_PATH. Empty means the overlay is disabled.

Attachment rules (conservative):
- Facts are keyed by release hospital id. The overlay's own ids are mapped through release_link, which the
  producer fills from the NK48 source row. Unlinked hospitals get no facts. An overlay with no release_link
  rows is unavailable until it is rebuilt with --release-db.
- A capability_evidence row becomes a fact only when identity_review holds a matched_unambiguous row that pairs
  the same source_id with the same overlay hospital_id. Ambiguous and unmatched rows never become facts. They are
  counted in review_counts for internal review only.
- Only documented source statuses become facts. Any other status stays unknown.
- Two different documented values for one hospital field give evidence_status 'conflicting' with no value.
- A field with no fact is 'unknown' with value None. Unknown is never rendered as absent.
- hospital_enrichment columns are not attached on their own. They carry no per-field source id.

Public surface for other engineers (the local pack pipeline imports this too):
    load_overlay(path) -> OverlayIndex            # uncached, read-only
    overlay_for_path(path) -> OverlayIndex        # cached by path, mtime and size
    OverlayIndex.fields_for(hospital_id) -> list[OverlayField]
    OverlayIndex.is_attached(hospital_id) -> bool
Every OverlayField carries redistribution == 'unresolved'. Do not write overlay-derived values into tracked
packs, fixtures or docs until that flag is resolved.
"""

from __future__ import annotations

import sqlite3
from collections import Counter, defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

EVIDENCE_STATUSES = ("documented_in_source", "unknown", "conflicting")
REDISTRIBUTION_UNRESOLVED = "unresolved"
MATCHED_DECISION = "matched_unambiguous"
# documented_in_source: CMCHIS EDC annexure rows (scripts/v2/enrich_edc_evidence.py). documented_limitation
# is deliberately not listed: a stated limitation is stored for review and never becomes a positive fact.
DOCUMENTED_SOURCE_STATUSES = frozenset({"documented_directory", "historical_documented", "documented_in_source"})
# Fields always reported, even when no fact exists, so the consumer sees them as unknown.
BASE_FIELDS = (
    "ct_scanner_centre",
    "mri_centre",
    "ct_128_slice_centre",
    "directory_phone",
    "emergency_phone",
    "operational_status",
)
REQUIRED_TABLES = ("hospital_enrichment", "capability_evidence", "identity_review", "source_registry", "release_link")
STATE_NOT_CONFIGURED = "not_configured"
STATE_CONFIGURED = "configured"
STATE_UNAVAILABLE = "unavailable"


class _OverlayUnavailable(Exception):
    """The configured file exists but is not a readable overlay."""


@dataclass(frozen=True)
class OverlayField:
    field: str
    value: str | None
    evidence_status: str
    source_ids: tuple[str, ...] = ()
    source_date: str | None = None
    redistribution: str = REDISTRIBUTION_UNRESOLVED

    def as_dict(self) -> dict[str, Any]:
        return {
            "field": self.field,
            "value": self.value,
            "evidence_status": self.evidence_status,
            "source_ids": list(self.source_ids),
            "source_date": self.source_date,
            "redistribution": self.redistribution,
        }


@dataclass(frozen=True)
class OverlayIndex:
    """Snapshot of the overlay. state is configured, not_configured or unavailable."""

    state: str
    attached: Mapping[str, Mapping[str, OverlayField]] = field(default_factory=dict)  # keyed by release hospital id
    review_counts: Mapping[str, int] = field(default_factory=dict)  # internal only, never sent to clients
    release_dataset_version: str | None = None

    @property
    def attached_hospital_count(self) -> int:
        return len(self.attached)

    def usable_for(self, dataset_version: str) -> bool:
        """True when the overlay was linked against this release. A different release must not attach facts."""
        return self.state == STATE_CONFIGURED and self.release_dataset_version == dataset_version

    def is_attached(self, hospital_id: str) -> bool:
        return hospital_id in self.attached

    def fields_for(self, hospital_id: str) -> list[OverlayField]:
        """Per-field view for one hospital. Missing fields are returned as unknown, never omitted."""
        facts = self.attached.get(hospital_id, {})
        names = list(BASE_FIELDS) + sorted(n for n in facts if n not in BASE_FIELDS)
        return [facts.get(n, OverlayField(field=n, value=None, evidence_status="unknown")) for n in names]


def _empty(state: str) -> OverlayIndex:
    return OverlayIndex(state=state)


def _resolved_path(path: str | Path | None) -> Path | None:
    if path is None or not str(path).strip():
        return None
    return Path(path)


def load_overlay(path: str | Path | None) -> OverlayIndex:
    """Read the overlay at path. Never writes. Never raises for a missing or unreadable file.

    A missing file (or an empty path) gives state not_configured. A file that is present but is not a
    valid overlay gives state unavailable.
    """
    target = _resolved_path(path)
    if target is None or not target.is_file():
        return _empty(STATE_NOT_CONFIGURED)
    try:
        return _read(target)
    except (sqlite3.Error, OSError, _OverlayUnavailable):
        return _empty(STATE_UNAVAILABLE)


def _read(target: Path) -> OverlayIndex:
    uri = target.resolve().as_uri() + "?mode=ro"
    con = sqlite3.connect(uri, uri=True)
    try:
        con.row_factory = sqlite3.Row
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        if not set(REQUIRED_TABLES) <= tables:
            raise _OverlayUnavailable("missing overlay tables")
        links = con.execute(
            "SELECT hospital_id, release_hospital_id, release_dataset_version FROM release_link"
        ).fetchall()
        if not links:
            raise _OverlayUnavailable("overlay is not linked to a release; rebuild with --release-db")
        versions = {r["release_dataset_version"] for r in links}
        if len(versions) != 1:
            raise _OverlayUnavailable("overlay links mix release versions")
        release_version = versions.pop()
        link_map = {r["hospital_id"]: r["release_hospital_id"] for r in links}
        review = con.execute(
            "SELECT source_id, decision, candidate_hospital_id FROM identity_review"
        ).fetchall()
        evidence = con.execute(
            "SELECT hospital_id, field, value, status, source_id, source_period "
            "FROM capability_evidence ORDER BY evidence_seq"
        ).fetchall()
        enrichment_rows = con.execute("SELECT COUNT(*) FROM hospital_enrichment").fetchone()[0]
    finally:
        con.close()

    matched_pairs = {
        (r["source_id"], r["candidate_hospital_id"])
        for r in review
        if r["decision"] == MATCHED_DECISION and r["candidate_hospital_id"]
    }
    review_counts: Counter[str] = Counter(r["decision"] for r in review)
    review_counts["hospital_enrichment_rows"] = int(enrichment_rows)

    grouped: dict[str, dict[str, list[sqlite3.Row]]] = defaultdict(lambda: defaultdict(list))
    evidence_attached = 0
    evidence_review_only = 0
    for row in evidence:
        documented = row["status"] in DOCUMENTED_SOURCE_STATUSES and (row["value"] or "").strip() != ""
        identity_ok = (row["source_id"], row["hospital_id"]) in matched_pairs
        release_id = link_map.get(row["hospital_id"])
        if documented and identity_ok and release_id is not None:
            grouped[release_id][row["field"]].append(row)
            evidence_attached += 1
        else:
            evidence_review_only += 1
    review_counts["evidence_rows_attached"] = evidence_attached
    review_counts["evidence_rows_review_only"] = evidence_review_only
    review_counts["identity_matches_without_release_link"] = sum(
        1 for pair in matched_pairs if pair[1] not in link_map
    )

    attached: dict[str, dict[str, OverlayField]] = {}
    for hospital_id, by_field in grouped.items():
        fields: dict[str, OverlayField] = {}
        for name, rows in by_field.items():
            values = sorted({r["value"].strip() for r in rows})
            sources = tuple(sorted({r["source_id"] for r in rows}))
            periods = sorted({r["source_period"] for r in rows if r["source_period"]})
            period = ", ".join(periods) if periods else None
            if len(values) == 1:
                fields[name] = OverlayField(name, values[0], "documented_in_source", sources, period)
            else:
                fields[name] = OverlayField(name, None, "conflicting", sources, period)
        attached[hospital_id] = fields
    return OverlayIndex(
        state=STATE_CONFIGURED,
        attached=attached,
        review_counts=dict(review_counts),
        release_dataset_version=release_version,
    )


_CACHE: dict[tuple[str, int, int], OverlayIndex] = {}


def overlay_for_path(path: str | Path | None) -> OverlayIndex:
    """load_overlay with a small cache keyed by resolved path, mtime and size. Rereads when the file changes."""
    target = _resolved_path(path)
    if target is None or not target.is_file():
        return _empty(STATE_NOT_CONFIGURED)
    stat = target.stat()
    key = (str(target.resolve()), stat.st_mtime_ns, stat.st_size)
    cached = _CACHE.get(key)
    if cached is None:
        _CACHE.clear()
        cached = load_overlay(target)
        _CACHE[key] = cached
    return cached
