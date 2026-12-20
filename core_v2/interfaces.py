"""Service protocols that M2 calls and M1 implements. Owner: M1. Contract: contracts/v2 and the v2 plans, section 6.

Payloads are JSON-shaped dicts that match contracts/v2/domain.schema.json and voice.schema.json.
They are validated at the boundary by tests (and by M2's gateway). Typed errors come from core_v2.errors.

Rules every implementation must keep:
- Never return destination_authorized=true. Engine output cannot authorize transport.
- Never treat missing or unknown capability data as present.
- Never accept care requirements from the caller; recompute them from observations.
"""
from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

Wire = dict[str, Any]
Constraints = Mapping[str, Any]


@runtime_checkable
class HospitalRepository(Protocol):
    """Read access to one immutable dataset release. M2 implements storage; M1 defines the search policy."""

    def get(self, hospital_id: str, dataset_version: str | None = None) -> Wire:
        """Return one hospital wire record. Raises HospitalNotFound or DatasetVersionMismatch."""

    def search(self, origin: Mapping[str, float], constraints: Constraints) -> list[Wire]:
        """Return candidate hospitals with usable coordinates, nearest first.

        Hospitals with unknown coordinates are never returned by spatial search.
        No fixed nearest-N cutoff: constraints decide. Ties are broken by hospital_id.
        """

    def get_evidence(self, evidence_ids: Sequence[str]) -> list[Wire]:
        """Return evidence records for the given IDs. Unknown IDs are omitted and reported by the caller."""

    def get_manifest(self) -> Wire:
        """Return the active release manifest (domain datasetManifest)."""


@runtime_checkable
class AssessmentService(Protocol):
    def evaluate(self, request: Wire) -> Wire:
        """Apply approved rules to a patient's observations. Returns an assessmentResponse. No LLM diagnosis."""


@runtime_checkable
class ReferralService(Protocol):
    async def evaluate(self, request: Wire) -> Wire:
        """Compare candidates against care requirements and rank them. Returns a referralResult.

        Real implementation: api/v2/referral_engine.py. Care requirements come only from the caller's
        care_requirements field (requirements_source "user_selected"), validated against the vocabulary. They
        are never inferred from observations or by a language model. Without them the result is
        insufficient_information. Unknown or conflicting capability is never treated as present, and no
        evidence is never treated as absent. Primary designation is off unless clinical rules are approved.

        Domain outcomes (no_eligible_candidate, insufficient_information) are results, not exceptions.
        """


@runtime_checkable
class NavigationService(Protocol):
    async def get_route(self, request: Wire) -> Wire:
        """Return a navigationRoute to the selected hospital. Same call for first route and reroute."""


@runtime_checkable
class GuidanceService(Protocol):
    def retrieve(self, request: Wire) -> Wire:
        """Return guidanceResponse. Only approved items may be returned when demo is off."""


@dataclass
class VoiceSession:
    """State held by the core for one websocket session. The gateway never inspects its internals."""

    session_id: str
    incident_id: str
    language: str
    expected_client_sequence: int = 0
    server_sequence: int = 0
    incident_revision: int | None = None  # set from context.update; required before observations
    active_turn_id: str | None = None
    active_response_id: str | None = None
    cancelled_responses: set[str] = field(default_factory=set)
    closed: bool = False
    # Bounded: a full queue applies backpressure to the producer. Observation events are never dropped.
    outbound: asyncio.Queue = field(default_factory=lambda: asyncio.Queue(maxsize=256))
    # Serialises emission so sequence numbers reach the queue in order.
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    # Background tasks for responses in progress. Owned by the implementation, not the gateway.
    tasks: set = field(default_factory=set)


@runtime_checkable
class VoiceService(Protocol):
    """Provider-independent voice session. Provider adapters (Saaras, Haiku, Bulbul) sit behind this (M1-05)."""

    async def open_session(self, context: Mapping[str, Any]) -> VoiceSession:
        """Create a session for a session.start payload. Raises VoiceProtocolError on bad context."""

    async def handle_event(self, session: VoiceSession, event: Wire) -> None:
        """Validate one client JSON event (sequence, turn rules, schema) and act on it.

        Raises VoiceProtocolError for protocol faults. Outbound items are read through events().
        """

    async def handle_audio(self, session: VoiceSession, audio: bytes) -> None:
        """Accept one binary input frame for the active turn. Raises VoiceProtocolError if no turn is open or the frame is too large."""

    def events(self, session: VoiceSession) -> AsyncIterator[Wire | bytes]:
        """Outbound stream in order: JSON events as dicts, output audio as bytes. Ends after session.closed."""

    async def close_session(self, session: VoiceSession, reason: str) -> None:
        """Close the session and emit session.closed. Idempotent."""
