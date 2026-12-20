"""Incident state store and the two transport workflows (WS4). Owner: M2 backend, prototype.

Every write runs in one BEGIN IMMEDIATE transaction and bumps the incident revision. Observations carry their
own revision; a write based on a stale revision is rejected with STALE_REVISION. Records are never deleted:
closing an incident sets a reason and keeps every row, and the audit log is append-only.

Way 1 (ambulance): EMS status is recorded as the user reports it (source user_reported). Only an explicit
ems_confirmed record carries a confirmer and a time. Candidates come from the referral seam
(services.referral), which this module consumes and never reimplements.

Way 2 (live navigation): starts only after EMS advice and a confirmed destination are recorded. Route and ETA
come only from the road router (OSRM). A failed or non-road result leaves the ETA unavailable and keeps the last
cached route with its timestamp. The engine never changes the destination; a destination change needs a
recorded instruction.

Unavailable external integrations raise ServiceNotConfigured (503, state not_configured). Nothing is simulated,
except the pre-arrival notification, which exists only in mock mode and is labelled MOCK.
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from api.v2.errors import ServiceNotConfigured
from api.v2.navigation_real import (
    DEVIATION_DEBOUNCE_S,
    DEVIATION_M,
    LOW_ACCURACY_M,
    ROUTE_REFRESH_S,
    STALE_GPS_S,
    distance_to_route_m,
    resolve_route,
)

MAX_PATIENTS = 20
PATH_NAVIGATION = "live_navigation"
PATH_AMBULANCE = "ambulance"
PATH_SELF_TRANSPORT = "self_transport"
TRANSPORT_EMS = "ems_directed"
TRANSPORT_SELF = "self_transport"
SELF_TRANSPORT_SOURCE = "user_directed"  # never ems_confirmed: the user chose this destination
SELF_TRANSPORT_GIVEN_BY = "bystander"
SELF_TRANSPORT_WARNING = "The destination was chosen by the user and is not authorised by EMS."
ROUTING_REASONS = {
    "routing_unavailable",
    "routing_not_configured",
    "routing_geometry_unsupported",
    "not_road_estimate",
    "destination_has_no_coordinates",
}
PRE_ARRIVAL_NOTE = (
    "MOCK pre-arrival notification. No real dispatch, no hospital receipt and no EMS confirmation is claimed."
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS incidents (
    incident_id TEXT PRIMARY KEY,
    revision INTEGER NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('open', 'closed')),
    dataset_version TEXT NOT NULL,
    rules_version TEXT NOT NULL,
    state_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS patients (
    incident_id TEXT NOT NULL REFERENCES incidents(incident_id),
    patient_id TEXT NOT NULL,
    age_group TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (incident_id, patient_id)
);
CREATE TABLE IF NOT EXISTS observations (
    incident_id TEXT NOT NULL,
    patient_id TEXT NOT NULL,
    observation_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    code TEXT NOT NULL,
    value_json TEXT NOT NULL,
    status TEXT NOT NULL,
    source TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    recorded_at TEXT NOT NULL,
    PRIMARY KEY (incident_id, patient_id, observation_id)
);
CREATE TABLE IF NOT EXISTS observation_revisions (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    incident_id TEXT NOT NULL,
    patient_id TEXT NOT NULL,
    observation_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    record_json TEXT NOT NULL,
    reason TEXT,
    recorded_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS referral_snapshots (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    incident_id TEXT NOT NULL,
    patient_id TEXT NOT NULL,
    incident_revision INTEGER NOT NULL,
    result_json TEXT NOT NULL,
    recorded_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_events (
    seq INTEGER PRIMARY KEY AUTOINCREMENT,
    incident_id TEXT NOT NULL,
    incident_revision INTEGER NOT NULL,
    kind TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    recorded_at TEXT NOT NULL
);
"""


class IncidentError(Exception):
    """A domain refusal. The route turns it into the standard error envelope with its reasons."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


def _ts(value: datetime) -> str:
    return value.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def _parse(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _utc_now() -> datetime:
    return datetime.now(UTC)


class IncidentStore:
    """SQLite store at one local path. Opens a short-lived connection per operation (thread-safe)."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        conn = self._connect()
        try:
            conn.executescript(SCHEMA)
        finally:
            conn.close()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            yield conn
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        finally:
            conn.close()

    @contextmanager
    def reader(self) -> Iterator[sqlite3.Connection]:
        conn = self._connect()
        try:
            yield conn
        finally:
            conn.close()


class IncidentService:
    def __init__(
        self,
        store: IncidentStore,
        *,
        services: Any,
        dataset_version: str,
        is_mock: bool,
        clock: Callable[[], datetime] = _utc_now,
        new_id: Callable[[], str] = lambda: str(uuid.uuid4()),
    ) -> None:
        self.store = store
        self.services = services
        self.dataset_version = dataset_version
        self.is_mock = is_mock
        self.clock = clock
        self.new_id = new_id

    # ---- wiring --------------------------------------------------------------------------------
    def _need(self, attr: str, label: str) -> Any:
        service = getattr(self.services, attr, None)
        if service is None:
            raise ServiceNotConfigured(
                f"{label} is not_configured in this build. The real implementation is not wired yet.",
                details={"dependency": label},
            )
        return service

    # ---- storage helpers -----------------------------------------------------------------------
    @staticmethod
    def _load(conn: sqlite3.Connection, incident_id: str) -> dict[str, Any] | None:
        row = conn.execute("SELECT * FROM incidents WHERE incident_id = ?", (incident_id,)).fetchone()
        if row is None:
            return None
        patients: list[dict[str, Any]] = []
        for prow in conn.execute(
            "SELECT patient_id, age_group FROM patients WHERE incident_id = ? ORDER BY rowid", (incident_id,)
        ):
            obs_rows = conn.execute(
                "SELECT * FROM observations WHERE incident_id = ? AND patient_id = ? ORDER BY rowid",
                (incident_id, prow["patient_id"]),
            ).fetchall()
            observations = [
                {
                    "observation_id": o["observation_id"],
                    "code": o["code"],
                    "value": json.loads(o["value_json"]),
                    "status": o["status"],
                    "source": o["source"],
                    "observed_at": o["observed_at"],
                    "revision": o["revision"],
                    "recorded_at": o["recorded_at"],
                }
                for o in obs_rows
            ]
            patients.append(
                {"patient_id": prow["patient_id"], "age_group": prow["age_group"], "observations": observations}
            )
        referrals: dict[str, dict[str, Any]] = {}
        for srow in conn.execute(
            "SELECT patient_id, incident_revision, result_json, recorded_at FROM referral_snapshots "
            "WHERE incident_id = ? ORDER BY seq",
            (incident_id,),
        ):
            referrals[srow["patient_id"]] = {
                "incident_revision": srow["incident_revision"],
                "result": json.loads(srow["result_json"]),
                "recorded_at": srow["recorded_at"],
            }
        return {
            "incident_id": row["incident_id"],
            "revision": row["revision"],
            "status": row["status"],
            "dataset_version": row["dataset_version"],
            "rules_version": row["rules_version"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "state": json.loads(row["state_json"]),
            "patients": patients,
            "referrals": referrals,
        }

    def _require(self, conn: sqlite3.Connection, incident_id: str, *, open_only: bool = True) -> dict[str, Any]:
        rec = self._load(conn, incident_id)
        if rec is None:
            raise IncidentError("INCIDENT_NOT_FOUND", "Incident not found.", {"incident_id": incident_id})
        if open_only and rec["status"] == "closed":
            raise IncidentError(
                "PRECONDITION_FAILED", "The incident is closed. Its record is kept and cannot change.",
                {"reasons": ["incident_closed"]},
            )
        return rec

    @staticmethod
    def _find_patient(rec: dict[str, Any], patient_id: str) -> dict[str, Any]:
        for patient in rec["patients"]:
            if patient["patient_id"] == patient_id:
                return patient
        raise IncidentError("INVALID_REQUEST", "That patient is not on this incident.", {"patient_id": patient_id})

    @staticmethod
    def _audit(conn: sqlite3.Connection, incident_id: str, revision: int, kind: str,
               payload: dict[str, Any], at: str) -> None:
        conn.execute(
            "INSERT INTO audit_events (incident_id, incident_revision, kind, payload_json, recorded_at) "
            "VALUES (?, ?, ?, ?, ?)",
            (incident_id, revision, kind, json.dumps(payload, sort_keys=True), at),
        )

    def _commit(self, conn: sqlite3.Connection, rec: dict[str, Any], kind: str, payload: dict[str, Any],
                now: datetime, *, status: str | None = None) -> None:
        """Bump the incident revision, store the state document and append one audit event."""
        at = _ts(now)
        new_revision = rec["revision"] + 1
        conn.execute(
            "UPDATE incidents SET revision = ?, state_json = ?, updated_at = ?, status = COALESCE(?, status) "
            "WHERE incident_id = ?",
            (new_revision, json.dumps(rec["state"], sort_keys=True), at, status, rec["incident_id"]),
        )
        self._audit(conn, rec["incident_id"], new_revision, kind, payload, at)
        rec["revision"] = new_revision
        rec["updated_at"] = at
        if status is not None:
            rec["status"] = status

    # ---- views ---------------------------------------------------------------------------------
    def _view(self, rec: dict[str, Any], now: datetime) -> dict[str, Any]:
        state = rec["state"]
        return {
            "incident_id": rec["incident_id"],
            "revision": rec["revision"],
            "status": rec["status"],
            "versions": {"dataset_version": rec["dataset_version"], "rules_version": rec["rules_version"]},
            "created_at": rec["created_at"],
            "updated_at": rec["updated_at"],
            "contact_status": state["contact_status"],
            "reporter_contact": state["reporter_contact"],
            "language": state["language"],
            "original_location": state["original_location"],
            "moving_location": state["moving_location"],
            "patient_count": len(rec["patients"]),
            "patients": [
                {
                    "patient_id": p["patient_id"],
                    "age_group": p["age_group"],
                    "observations": p["observations"],
                }
                for p in rec["patients"]
            ],
            "transport": {
                "path": state["transport_path"],
                "ems_status": state["ems_status"],
                "transport_advice": state["transport_advice"],
            },
            "destination": state["destination"],
            "instructions": state["instructions"],
            "candidates": self._candidates_view(rec),
            "navigation": self._navigation_view(state["navigation"], state["moving_location"], now),
            "closed": state["closed"],
            "pre_arrival_notification": (
                {"state": "mock_available", "label": "MOCK"} if self.is_mock else {"state": "not_offered"}
            ),
        }

    def _candidates_view(self, rec: dict[str, Any]) -> dict[str, Any]:
        if getattr(self.services, "referral", None) is None:
            return {"state": "unavailable", "reason": "referral_service_not_configured", "items": []}
        if not rec["referrals"]:
            return {"state": "not_requested", "reason": None, "items": []}
        items = [
            {
                "patient_id": pid,
                "incident_revision": snap["incident_revision"],
                "stale": snap["incident_revision"] != rec["revision"],
                "result": snap["result"],
            }
            for pid, snap in rec["referrals"].items()
        ]
        return {"state": "available", "reason": None, "items": items}

    def _navigation_view(self, nav: dict[str, Any] | None, moving: dict[str, Any] | None,
                         now: datetime) -> dict[str, Any] | None:
        if nav is None:
            return None
        warnings: list[dict[str, str]] = []
        if nav.get("transport_mode") == TRANSPORT_SELF:
            warnings.append({
                "code": "not_ems_authorised",
                "message": SELF_TRANSPORT_WARNING,
                "still_works": "Route and ETA come from the road router only. The destination stays as chosen.",
            })
        if nav["state"] == "active" and moving is not None:
            age = (now - _parse(moving["captured_at"])).total_seconds()
            if age > STALE_GPS_S:
                warnings.append({
                    "code": "stale_gps",
                    "message": f"The GPS fix is older than {STALE_GPS_S} seconds.",
                    "still_works": "The last route and ETA stay visible. Position may be out of date.",
                })
            accuracy = moving.get("accuracy_m")
            if accuracy is None:
                warnings.append({
                    "code": "accuracy_unknown",
                    "message": "The GPS accuracy is not reported.",
                    "still_works": "The position is shown without an accuracy radius.",
                })
            elif accuracy > LOW_ACCURACY_M:
                warnings.append({
                    "code": "low_accuracy",
                    "message": f"The GPS accuracy is worse than {LOW_ACCURACY_M:.0f} m.",
                    "still_works": "The position is shown with its accuracy radius. Treat it as approximate.",
                })
        if nav.get("permission") == "lost":
            warnings.append({
                "code": "permission_lost",
                "message": "Location permission is lost.",
                "still_works": "Tracking has stopped. The last route and ETA remain visible.",
            })
        if nav.get("network") == "offline":
            warnings.append({
                "code": "network_lost",
                "message": "The network is lost.",
                "still_works": "The cached route is shown with its timestamp. The ETA is unavailable.",
            })
        if nav["eta"].get("reason") in ROUTING_REASONS:
            warnings.append({
                "code": "routing_unavailable",
                "message": "Road routing is unavailable.",
                "still_works": "The cached route is shown with its timestamp. The ETA is unavailable.",
            })
        return {
            "state": nav["state"],
            "destination_hospital_id": nav["destination_hospital_id"],
            "started_at": nav["started_at"],
            "arrived_at": nav.get("arrived_at"),
            "stopped_at": nav.get("stopped_at"),
            "tracking": nav["state"] == "active",
            "transport_mode": nav.get("transport_mode", TRANSPORT_EMS),
            "source": nav.get("source"),
            "destination_authorized": False,
            "route": nav.get("route"),
            "route_state": nav.get("route_state", "none"),
            "eta": nav["eta"],
            "off_route": nav.get("off_route_since") is not None,
            "reroute_count": nav.get("reroute_count", 0),
            "permission": nav.get("permission", "granted"),
            "network": nav.get("network", "online"),
            "last_fix": moving,
            "warnings": warnings,
        }

    # ---- public operations ---------------------------------------------------------------------
    def create(self, body: dict[str, Any]) -> dict[str, Any]:
        if body["dataset_version"] != self.dataset_version:
            raise IncidentError(
                "DATASET_VERSION_MISMATCH",
                f"release {body['dataset_version']} is not active",
                {"active": self.dataset_version},
            )
        now = self.clock()
        incident_id = self.new_id()
        location = dict(body["original_location"])
        location["received_at"] = _ts(now)
        state = {
            "contact_status": body["contact_status"],
            "reporter_contact": body.get("reporter_contact"),
            "language": body["language"],
            "original_location": location,
            "moving_location": None,
            "ems_status": None,
            "transport_advice": None,
            "transport_path": None,
            "destination": None,
            "instructions": [],
            "navigation": None,
            "closed": None,
        }
        at = _ts(now)
        with self.store.transaction() as conn:
            conn.execute(
                "INSERT INTO incidents (incident_id, revision, status, dataset_version, rules_version, "
                "state_json, created_at, updated_at) VALUES (?, 1, 'open', ?, ?, ?, ?, ?)",
                (incident_id, body["dataset_version"], body["rules_version"], json.dumps(state, sort_keys=True),
                 at, at),
            )
            self._audit(conn, incident_id, 1, "created",
                        {"dataset_version": body["dataset_version"], "rules_version": body["rules_version"]}, at)
        return self.get(incident_id)

    def get(self, incident_id: str) -> dict[str, Any]:
        with self.store.reader() as conn:
            rec = self._load(conn, incident_id)
        if rec is None:
            raise IncidentError("INCIDENT_NOT_FOUND", "Incident not found.", {"incident_id": incident_id})
        return self._view(rec, self.clock())

    def add_patient(self, incident_id: str, body: dict[str, Any]) -> dict[str, Any]:
        now = self.clock()
        with self.store.transaction() as conn:
            rec = self._require(conn, incident_id)
            if any(p["patient_id"] == body["patient_id"] for p in rec["patients"]):
                raise IncidentError("PRECONDITION_FAILED", "That patient already exists on this incident.",
                                    {"reasons": ["patient_exists"]})
            if len(rec["patients"]) >= MAX_PATIENTS:
                raise IncidentError("INVALID_REQUEST", f"An incident holds at most {MAX_PATIENTS} patients.")
            at = _ts(now)
            conn.execute(
                "INSERT INTO patients (incident_id, patient_id, age_group, created_at) VALUES (?, ?, ?, ?)",
                (incident_id, body["patient_id"], body["age_group"], at),
            )
            self._commit(conn, rec, "patient_added", {"patient_id": body["patient_id"]}, now)
        return self.get(incident_id)

    def write_observation(self, incident_id: str, patient_id: str, observation_id: str,
                          body: dict[str, Any], *, correction: bool = False) -> dict[str, Any]:
        now = self.clock()
        with self.store.transaction() as conn:
            rec = self._require(conn, incident_id)
            patient = self._find_patient(rec, patient_id)
            current = next((o for o in patient["observations"] if o["observation_id"] == observation_id), None)
            if correction and current is None:
                raise IncidentError("PRECONDITION_FAILED", "There is no observation to correct.",
                                    {"reasons": ["no_observation_to_correct"]})
            current_revision = current["revision"] if current else 0
            if body["expected_revision"] != current_revision:
                raise IncidentError(
                    "STALE_REVISION",
                    "This change is based on an old revision. Reload the incident and try again.",
                    {"observation_id": observation_id, "current_revision": current_revision,
                     "expected_revision": body["expected_revision"]},
                )
            at = _ts(now)
            new_revision = current_revision + 1
            record = {
                "observation_id": observation_id,
                "code": body["code"],
                "value": body["value"],
                "status": body["status"],
                "source": body["source"],
                "observed_at": body["observed_at"],
                "revision": new_revision,
                "recorded_at": at,
            }
            value_json = json.dumps(body["value"])
            if current is None:
                conn.execute(
                    "INSERT INTO observations (incident_id, patient_id, observation_id, revision, code, value_json, "
                    "status, source, observed_at, recorded_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (incident_id, patient_id, observation_id, new_revision, body["code"], value_json,
                     body["status"], body["source"], body["observed_at"], at),
                )
            else:
                conn.execute(
                    "UPDATE observations SET revision = ?, code = ?, value_json = ?, status = ?, source = ?, "
                    "observed_at = ?, recorded_at = ? WHERE incident_id = ? AND patient_id = ? AND observation_id = ?",
                    (new_revision, body["code"], value_json, body["status"], body["source"],
                     body["observed_at"], at, incident_id, patient_id, observation_id),
                )
            conn.execute(
                "INSERT INTO observation_revisions (incident_id, patient_id, observation_id, revision, record_json, "
                "reason, recorded_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (incident_id, patient_id, observation_id, new_revision, json.dumps(record, sort_keys=True),
                 body.get("reason"), at),
            )
            self._commit(
                conn, rec, "observation_corrected" if correction else "observation_recorded",
                {"patient_id": patient_id, "observation_id": observation_id, "revision": new_revision,
                 "status": body["status"]},
                now,
            )
        return self.get(incident_id)

    def record_ems(self, incident_id: str, body: dict[str, Any]) -> dict[str, Any]:
        now = self.clock()
        at = _ts(now)
        with self.store.transaction() as conn:
            rec = self._require(conn, incident_id)
            state = rec["state"]
            nav = state["navigation"]
            if (body.get("status") in ("on_the_way", "arrived") and nav is not None
                    and nav["state"] == "active" and nav.get("transport_mode") == TRANSPORT_SELF):
                raise IncidentError("PRECONDITION_FAILED",
                                    "Self-transport is in progress. An ambulance path cannot be started now.",
                                    {"reasons": ["self_transport_in_progress"]})
            if body.get("status") is not None:
                state["ems_status"] = {
                    "status": body["status"],
                    "source": body["source"],
                    "recorded_at": at,
                    "confirmed_by": body.get("confirmed_by"),
                    "confirmed_at": body.get("confirmed_at"),
                }
                state["transport_path"] = PATH_AMBULANCE
            if body.get("transport_advice") is not None:
                advice = body["transport_advice"]
                state["transport_advice"] = {
                    "advised_by": advice["advised_by"],
                    "advised_at": advice["advised_at"],
                    "source": body["source"],
                    "confirmed_by": body.get("confirmed_by"),
                    "confirmed_at": body.get("confirmed_at"),
                    "recorded_at": at,
                }
            self._commit(conn, rec, "ems_status_recorded",
                         {"status": body.get("status"), "source": body["source"],
                          "transport_advice": body.get("transport_advice") is not None}, now)
        return self.get(incident_id)

    def set_destination(self, incident_id: str, body: dict[str, Any]) -> dict[str, Any]:
        repo = self._need("hospital_repository", "hospital repository")
        now = self.clock()
        at = _ts(now)
        hospital_id = body["hospital_id"]
        with self.store.transaction() as conn:
            rec = self._require(conn, incident_id)
            state = rec["state"]
            nav = state["navigation"]
            if nav is not None and nav["state"] == "arrived":
                raise IncidentError("PRECONDITION_FAILED", "The incident has arrived. The destination is fixed.",
                                    {"reasons": ["navigation_arrived"]})
            current = state["destination"]
            if current is not None and current["hospital_id"] == hospital_id:
                return self.get(incident_id)  # no change, nothing recorded
            if nav is not None and nav["state"] == "active" and nav.get("transport_mode") == TRANSPORT_SELF:
                raise IncidentError("PRECONDITION_FAILED",
                                    "Self-transport is in progress. The destination is fixed for this trip.",
                                    {"reasons": ["self_transport_destination_fixed"]})
            rank = None
            if body["selection"] == "candidate":
                rank = self._candidate_rank(rec, hospital_id)
                if rank is None:
                    raise IncidentError("INVALID_REQUEST",
                                        "That hospital is not in the current referral result for this incident.",
                                        {"hospital_id": hospital_id})
            instruction = body.get("instruction")
            if current is not None and instruction is None:
                raise IncidentError(
                    "PRECONDITION_FAILED",
                    "A confirmed destination can only change with a recorded instruction (who and when).",
                    {"reasons": ["override_requires_instruction"]},
                )
            if (
                current is not None
                and nav is not None
                and nav["state"] == "active"
                and (instruction["role"] != "ems" or instruction["source"] != "ems_confirmed")
            ):
                raise IncidentError(
                    "PRECONDITION_FAILED",
                    "Changing the hospital during live navigation needs a renewed EMS confirmation.",
                    {"reasons": ["renewed_ems_confirmation_required"]},
                )
            instruction_index = None
            if instruction is not None:
                state["instructions"].append({
                    "kind": "destination",
                    "hospital_id": hospital_id,
                    "selection": body["selection"],
                    "given_by": instruction["given_by"],
                    "role": instruction["role"],
                    "source": instruction["source"],
                    "given_at": instruction["given_at"],
                    "recorded_at": at,
                })
                instruction_index = len(state["instructions"]) - 1
            hospital = repo.get(hospital_id, self.dataset_version)
            state["destination"] = self._destination_record(
                hospital, hospital_id, body["selection"], rank, at, instruction_index)
            if nav is not None and nav["state"] == "active":
                self._plan(state, now)
            self._commit(conn, rec, "destination_set",
                         {"hospital_id": hospital_id, "selection": body["selection"],
                          "instruction_recorded": instruction is not None}, now)
        return self.get(incident_id)

    def _destination_record(self, hospital: dict[str, Any], hospital_id: str, selection: str,
                            rank: str | None, at: str, instruction_index: int | None) -> dict[str, Any]:
        return {
            "hospital_id": hospital_id,
            "name": (hospital.get("name") or {}).get("en") or hospital_id,
            "district": hospital.get("district"),
            "coordinates": hospital.get("coordinates"),
            "entrance_coordinates": hospital.get("entrance_coordinates"),
            "coordinates_verified": hospital.get("coordinates_verified"),
            "emergency_phone": hospital.get("emergency_phone"),
            "phone_verified": hospital.get("phone_verified"),
            "selection": selection,
            "rank": rank,
            "selected_at": at,
            "dataset_version": self.dataset_version,
            "instruction_index": instruction_index,
        }

    @staticmethod
    def _candidate_rank(rec: dict[str, Any], hospital_id: str) -> str | None:
        for snap in rec["referrals"].values():
            result = snap["result"]
            primary = result.get("primary")
            if primary and primary.get("hospital_id") == hospital_id:
                return "primary"
            if any(b.get("hospital_id") == hospital_id for b in result.get("backups", [])):
                return "backup"
            if any(c.get("hospital_id") == hospital_id for c in result.get("candidates") or []):
                return "ranked"  # not-approved mode: decision support list, no primary designated
        return None

    def start_navigation(self, incident_id: str, body: dict[str, Any]) -> dict[str, Any]:
        now = self.clock()
        at = _ts(now)
        with self.store.transaction() as conn:
            rec = self._require(conn, incident_id)
            state = rec["state"]
            reasons: list[str] = []
            nav = state["navigation"]
            if nav is not None and nav["state"] == "active":
                reasons.append("navigation_already_active")
            if nav is not None and nav["state"] != "active":
                reasons.append("navigation_already_finished")
            if state["transport_advice"] is None:
                reasons.append("ems_advice_not_recorded")
            if state["destination"] is None:
                reasons.append("destination_not_confirmed")
            ems = state["ems_status"]
            if ems is not None and ems["status"] in ("on_the_way", "arrived"):
                reasons.append("ambulance_path_in_use")
            if reasons:
                raise IncidentError(
                    "PRECONDITION_FAILED",
                    "Live navigation is not available: " + ", ".join(reasons).replace("_", " ") + ".",
                    {"reasons": reasons},
                )
            state["moving_location"] = self._fix_record(body["fix"], now)
            state["transport_path"] = PATH_NAVIGATION
            state["navigation"] = self._new_navigation(
                at, state["destination"]["hospital_id"], TRANSPORT_EMS, state["transport_advice"]["source"])
            self._plan(state, now)
            self._commit(conn, rec, "navigation_started",
                         {"destination_hospital_id": state["destination"]["hospital_id"],
                          "route_state": state["navigation"]["route_state"]}, now)
        return self.get(incident_id)

    @staticmethod
    def _new_navigation(at: str, hospital_id: str, transport_mode: str, source: str | None) -> dict[str, Any]:
        return {
            "state": "active",
            "transport_mode": transport_mode,
            "source": source,
            "destination_hospital_id": hospital_id,
            "started_at": at,
            "arrived_at": None,
            "stopped_at": None,
            "route": None,
            "route_state": "none",
            "eta": {"state": "unavailable", "reason": "not_planned", "duration_s": None,
                    "distance_m": None, "eta_at": None},
            "route_attempt_at": None,
            "off_route_since": None,
            "reroute_count": 0,
            "permission": "granted",
            "network": "online",
        }

    def start_self_transport(self, incident_id: str, body: dict[str, Any]) -> dict[str, Any]:
        """Self-transport (no ambulance). EMS advice is not required. The destination is a current referral
        candidate or an explicit release hospital, recorded as user_directed. Never EMS-authorised."""
        repo = self._need("hospital_repository", "hospital repository")
        now = self.clock()
        at = _ts(now)
        hospital_id = body["hospital_id"]
        selection = body["selection"]
        with self.store.transaction() as conn:
            rec = self._require(conn, incident_id)
            state = rec["state"]
            nav = state["navigation"]
            reasons: list[str] = []
            if nav is not None and nav["state"] == "active":
                reasons.append("navigation_already_active")
            elif nav is not None:
                reasons.append("navigation_already_finished")
            ems = state["ems_status"]
            if ems is not None and ems["status"] in ("on_the_way", "arrived"):
                reasons.append("ambulance_path_in_use")
            if reasons:
                raise IncidentError(
                    "PRECONDITION_FAILED",
                    "Self-transport navigation is not available: " + ", ".join(reasons).replace("_", " ") + ".",
                    {"reasons": reasons},
                )
            rank = None
            if selection == "candidate":
                rank = self._candidate_rank(rec, hospital_id)
                if rank is None:
                    raise IncidentError("INVALID_REQUEST",
                                        "That hospital is not in the current referral result for this incident.",
                                        {"hospital_id": hospital_id})
            hospital = repo.get(hospital_id, self.dataset_version)  # unknown release hospital: 404
            instruction_index = len(state["instructions"])
            state["instructions"].append({
                "kind": "destination",
                "hospital_id": hospital_id,
                "selection": selection,
                "given_by": SELF_TRANSPORT_GIVEN_BY,
                "role": "bystander",
                "source": SELF_TRANSPORT_SOURCE,
                "given_at": at,
                "recorded_at": at,
            })
            state["destination"] = self._destination_record(
                hospital, hospital_id, selection, rank, at, instruction_index)
            state["moving_location"] = self._fix_record(body["fix"], now)
            state["transport_path"] = PATH_SELF_TRANSPORT
            state["navigation"] = self._new_navigation(at, hospital_id, TRANSPORT_SELF, SELF_TRANSPORT_SOURCE)
            self._plan(state, now)
            self._commit(conn, rec, "self_transport_started",
                         {"destination_hospital_id": hospital_id, "selection": selection,
                          "route_state": state["navigation"]["route_state"]}, now)
        return self.get(incident_id)

    def update_navigation(self, incident_id: str, body: dict[str, Any]) -> dict[str, Any]:
        now = self.clock()
        with self.store.transaction() as conn:
            rec = self._require(conn, incident_id)
            state = rec["state"]
            nav = state["navigation"]
            if nav is None or nav["state"] != "active":
                raise IncidentError("PRECONDITION_FAILED", "Live navigation is not active.",
                                    {"reasons": ["navigation_not_active"]})
            nav["permission"] = body.get("permission", "granted")
            nav["network"] = body.get("network", "online")
            fix = body.get("fix")
            reroute = False
            off_route_now = False
            if fix is not None:
                state["moving_location"] = self._fix_record(fix, now)
                route = nav.get("route")
                if route is not None:
                    deviation = distance_to_route_m(fix["lat"], fix["lon"], route["coordinates"])
                    if deviation > DEVIATION_M:
                        off_route_now = True
                        if nav.get("off_route_since") is None:
                            nav["off_route_since"] = fix["captured_at"]
                        elapsed = (_parse(fix["captured_at"]) - _parse(nav["off_route_since"])).total_seconds()
                        reroute = elapsed >= DEVIATION_DEBOUNCE_S
                    else:
                        nav["off_route_since"] = None
            if reroute:
                nav["reroute_count"] = nav.get("reroute_count", 0) + 1
                nav["off_route_since"] = None
            # A periodic refresh must not replace the route while the fix is off it: the deviation is measured
            # against the last route, and the reroute happens only after the debounce.
            if fix is not None and (reroute or (self._route_due(nav, now) and not off_route_now)) or fix is None and self._route_due(nav, now) and nav["permission"] != "lost":
                self._plan(state, now)
            self._commit(conn, rec, "navigation_updated",
                         {"rerouted": reroute, "permission": nav["permission"], "network": nav["network"]}, now)
        return self.get(incident_id)

    def arrive(self, incident_id: str, body: dict[str, Any]) -> dict[str, Any]:
        now = self.clock()
        with self.store.transaction() as conn:
            rec = self._require(conn, incident_id)
            state = rec["state"]
            nav = state["navigation"]
            if nav is None or nav["state"] != "active":
                raise IncidentError("PRECONDITION_FAILED", "Live navigation is not active.",
                                    {"reasons": ["navigation_not_active"]})
            if body.get("fix") is not None:
                state["moving_location"] = self._fix_record(body["fix"], now)
            nav["state"] = "arrived"
            nav["arrived_at"] = _ts(now)
            self._commit(conn, rec, "arrived", {"destination_hospital_id": nav["destination_hospital_id"]}, now)
        return self.get(incident_id)

    def close(self, incident_id: str, body: dict[str, Any]) -> dict[str, Any]:
        now = self.clock()
        at = _ts(now)
        with self.store.transaction() as conn:
            rec = self._require(conn, incident_id)
            state = rec["state"]
            state["closed"] = {"reason": body["reason"], "closed_at": at}
            nav = state["navigation"]
            if nav is not None and nav["state"] == "active":
                nav["state"] = "stopped_incident_closed"
                nav["stopped_at"] = at
            self._commit(conn, rec, "closed", {"reason": body["reason"]}, now, status="closed")
        return self.get(incident_id)

    async def run_referral(self, incident_id: str, patient_id: str,
                           care_requirements: dict[str, Any] | None = None) -> dict[str, Any]:
        """Way 1 candidates: consult the referral seam for one patient and keep the result with its revision."""
        referral = self._need("referral", "referral service")
        with self.store.reader() as conn:
            rec = self._require(conn, incident_id)
        patient = self._find_patient(rec, patient_id)
        origin = rec["state"]["original_location"]
        if origin.get("lat") is None or origin.get("lon") is None:
            raise IncidentError(
                "PRECONDITION_FAILED",
                "The original location has no coordinates (manual landmark only). A referral cannot run.",
                {"reasons": ["origin_has_no_coordinates"]},
            )
        request = {
            "incident_id": incident_id,
            "incident_revision": rec["revision"],
            "patient": {
                "patient_id": patient["patient_id"],
                "age_group": patient["age_group"],
                "observations": [
                    {k: o[k] for k in ("observation_id", "code", "value", "status", "source", "observed_at")}
                    for o in patient["observations"]
                ],
            },
            "origin": {
                "lat": origin["lat"], "lon": origin["lon"], "accuracy_m": origin.get("accuracy_m"),
                "heading_deg": None, "captured_at": origin["captured_at"], "source": origin["source"],
            },
            "dataset_version": rec["dataset_version"],
            "rules_version": rec["rules_version"],
            "care_requirements": care_requirements,
        }
        result = await referral.evaluate(request)
        now = self.clock()
        with self.store.transaction() as conn:
            self._require(conn, incident_id)
            conn.execute(
                "INSERT INTO referral_snapshots (incident_id, patient_id, incident_revision, result_json, recorded_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (incident_id, patient_id, rec["revision"], json.dumps(result, sort_keys=True), _ts(now)),
            )
            self._audit(conn, incident_id, rec["revision"], "referral_recorded",
                        {"patient_id": patient_id, "status": result.get("status")}, _ts(now))
        return self.get(incident_id)

    def pre_arrival(self, incident_id: str) -> dict[str, Any]:
        if not self.is_mock:
            raise ServiceNotConfigured(
                "Pre-arrival notification is not offered in this build.",
                details={"dependency": "pre-arrival notification"},
            )
        now = self.clock()
        with self.store.transaction() as conn:
            rec = self._require(conn, incident_id)
            self._commit(conn, rec, "pre_arrival_notification_mock", {"label": "MOCK"}, now)
        return {"label": "MOCK", "state": "recorded", "note": PRE_ARRIVAL_NOTE}

    # ---- navigation internals -----------------------------------------------------------------
    @staticmethod
    def _fix_record(fix: dict[str, Any], now: datetime) -> dict[str, Any]:
        return {
            "lat": fix["lat"],
            "lon": fix["lon"],
            "accuracy_m": fix.get("accuracy_m"),
            "captured_at": fix["captured_at"],
            "source": fix["source"],
            "received_at": _ts(now),
        }

    @staticmethod
    def _route_due(nav: dict[str, Any], now: datetime) -> bool:
        attempt = nav.get("route_attempt_at")
        if attempt is None or nav.get("route") is None:
            return True
        return (now - _parse(attempt)).total_seconds() >= ROUTE_REFRESH_S

    def _plan(self, state: dict[str, Any], now: datetime) -> None:
        """Refresh the road route and ETA from OSRM only. Keeps the cached route when routing fails."""
        nav = state["navigation"]
        destination = state["destination"]
        moving = state["moving_location"]
        nav["route_attempt_at"] = _ts(now)
        if destination is None or moving is None:
            nav["eta"] = {"state": "unavailable", "reason": "destination_not_confirmed", "duration_s": None,
                          "distance_m": None, "eta_at": None}
            return
        if destination.get("coordinates") is None:
            nav["eta"] = {"state": "unavailable", "reason": "destination_has_no_coordinates", "duration_s": None,
                          "distance_m": None, "eta_at": None}
            return
        routing = getattr(self.services, "routing", None)
        target = {"hospital_id": destination["hospital_id"], "coordinates": destination["coordinates"]}
        result = resolve_route(routing, {"lat": moving["lat"], "lon": moving["lon"]}, target,
                               nav.get("route"), new_id=self.new_id)
        nav["route"] = result["route"]
        nav["route_state"] = result["route_state"]
        nav["eta"] = result["eta"]
        nav["destination_hospital_id"] = destination["hospital_id"]
