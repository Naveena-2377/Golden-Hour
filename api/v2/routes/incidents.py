"""/v2/incidents: incident state, Way 1 and Way 2 transport workflows, handover and close. Owner: M2 (WS4).

Routes validate input with api.v2.models, call IncidentService, and return its dicts. Domain refusals
(IncidentError) become the standard error envelope with their reasons in details. Unavailable external
integrations raise ServiceNotConfigured (503, state not_configured) through the core error handler.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, Path, Request
from fastapi.responses import JSONResponse

from api.v2.dependencies import get_services
from api.v2.errors import envelope
from api.v2.handover import build_handover
from api.v2.incidents import IncidentError, IncidentService, IncidentStore
from api.v2.models import (
    STABLE_ID_PATTERN,
    UUID_PATTERN,
    ArriveWrite,
    CloseWrite,
    DestinationWrite,
    EmsStatusWrite,
    IncidentCreate,
    NavigationStartWrite,
    NavigationUpdateWrite,
    ObservationCorrection,
    ObservationWrite,
    PatientCreate,
    ReferralRunWrite,
    SelfTransportStartWrite,
)

router = APIRouter(tags=["incidents"])

IncidentId = Annotated[str, Path(pattern=UUID_PATTERN)]
StableIdPath = Annotated[str, Path(pattern=STABLE_ID_PATTERN)]


def get_incident_service(request: Request) -> IncidentService:
    """One IncidentService per app. Tests may set app.state.v2_incidents before the first request."""
    existing = getattr(request.app.state, "v2_incidents", None)
    if existing is not None:
        return existing
    settings = request.app.state.v2_settings
    services = get_services(request)
    service = IncidentService(
        IncidentStore(settings.incident_db_path),
        services=services,
        dataset_version=settings.dataset_version,
        is_mock=settings.is_mock,
    )
    request.app.state.v2_incidents = service
    return service


Service = Annotated[IncidentService, Depends(get_incident_service)]


def _refusal(request: Request, exc: IncidentError) -> JSONResponse:
    return envelope(request, exc.code, message=exc.message, details=exc.details)


@router.post("/v2/incidents", status_code=201, operation_id="postIncident", summary="Start an incident",
             responses={404: {"description": "INCIDENT_NOT_FOUND"}, 409: {"description": "DATASET_VERSION_MISMATCH"},
                        422: {"description": "INVALID_REQUEST"}})
async def post_incident(request: Request, body: IncidentCreate, service: Service) -> Any:
    try:
        return service.create(body.model_dump(mode="json"))
    except IncidentError as exc:
        return _refusal(request, exc)


@router.get("/v2/incidents/{incident_id}", operation_id="getIncident", summary="Incident state")
async def get_incident(request: Request, incident_id: IncidentId, service: Service) -> Any:
    try:
        return service.get(incident_id)
    except IncidentError as exc:
        return _refusal(request, exc)


@router.post("/v2/incidents/{incident_id}/patients", status_code=201, operation_id="postIncidentPatient",
             summary="Add a patient (up to 20 per incident)")
async def post_patient(request: Request, incident_id: IncidentId, body: PatientCreate, service: Service) -> Any:
    try:
        return service.add_patient(incident_id, body.model_dump(mode="json"))
    except IncidentError as exc:
        return _refusal(request, exc)


@router.put("/v2/incidents/{incident_id}/patients/{patient_id}/observations/{observation_id}",
            operation_id="putIncidentObservation", summary="Record or update an observation (new revision)")
async def put_observation(request: Request, incident_id: IncidentId, patient_id: StableIdPath,
                          observation_id: StableIdPath, body: ObservationWrite, service: Service) -> Any:
    try:
        return service.write_observation(incident_id, patient_id, observation_id, body.model_dump(mode="json"))
    except IncidentError as exc:
        return _refusal(request, exc)


@router.post("/v2/incidents/{incident_id}/patients/{patient_id}/observations/{observation_id}/correct",
             operation_id="postIncidentObservationCorrection",
             summary="Correct an observation: a new revision with a reason; stale revisions are rejected")
async def post_correction(request: Request, incident_id: IncidentId, patient_id: StableIdPath,
                          observation_id: StableIdPath, body: ObservationCorrection, service: Service) -> Any:
    try:
        return service.write_observation(incident_id, patient_id, observation_id, body.model_dump(mode="json"),
                                         correction=True)
    except IncidentError as exc:
        return _refusal(request, exc)


@router.post("/v2/incidents/{incident_id}/patients/{patient_id}/referral", operation_id="postIncidentReferral",
             summary="Run the referral seam for one patient and keep the result (Way 1 candidates)",
             responses={503: {"description": "PROVIDER_UNAVAILABLE (referral not_configured)"}})
async def post_referral(request: Request, incident_id: IncidentId, patient_id: StableIdPath,
                        service: Service, body: ReferralRunWrite | None = None) -> Any:
    care = body.care_requirements.model_dump(mode="json") if body and body.care_requirements else None
    try:
        return await service.run_referral(incident_id, patient_id, care_requirements=care)
    except IncidentError as exc:
        return _refusal(request, exc)


@router.post("/v2/incidents/{incident_id}/ems-status", operation_id="postIncidentEmsStatus",
             summary="Record ambulance status (user_reported or ems_confirmed) and EMS transport advice")
async def post_ems_status(request: Request, incident_id: IncidentId, body: EmsStatusWrite, service: Service) -> Any:
    try:
        return service.record_ems(incident_id, body.model_dump(mode="json"))
    except IncidentError as exc:
        return _refusal(request, exc)


@router.post("/v2/incidents/{incident_id}/destination", operation_id="postIncidentDestination",
             summary="Confirm a candidate destination, or change it with a recorded instruction")
async def post_destination(request: Request, incident_id: IncidentId, body: DestinationWrite,
                           service: Service) -> Any:
    try:
        return service.set_destination(incident_id, body.model_dump(mode="json"))
    except IncidentError as exc:
        return _refusal(request, exc)


@router.post("/v2/incidents/{incident_id}/navigation/start", operation_id="postIncidentNavigationStart",
             summary="Start live navigation (needs EMS advice and a confirmed destination; else 409)")
async def post_navigation_start(request: Request, incident_id: IncidentId, body: NavigationStartWrite,
                                service: Service) -> Any:
    try:
        return service.start_navigation(incident_id, body.model_dump(mode="json"))
    except IncidentError as exc:
        return _refusal(request, exc)


@router.post("/v2/incidents/{incident_id}/navigation/self-transport/start",
             operation_id="postIncidentSelfTransportStart",
             summary="Start self-transport navigation (no ambulance). Destination: a current referral candidate or "
                     "a release hospital. EMS advice is not required. Recorded as user_directed, not EMS-authorised.",
             responses={404: {"description": "HOSPITAL_NOT_FOUND"}, 409: {"description": "PRECONDITION_FAILED"},
                        422: {"description": "INVALID_REQUEST"}, 503: {"description": "not_configured"}})
async def post_self_transport_start(request: Request, incident_id: IncidentId, body: SelfTransportStartWrite,
                                    service: Service) -> Any:
    try:
        return service.start_self_transport(incident_id, body.model_dump(mode="json"))
    except IncidentError as exc:
        return _refusal(request, exc)


@router.post("/v2/incidents/{incident_id}/navigation/update", operation_id="postIncidentNavigationUpdate",
             summary="Report a GPS fix, permission or network state; reroutes after debounce")
async def post_navigation_update(request: Request, incident_id: IncidentId, body: NavigationUpdateWrite,
                                 service: Service) -> Any:
    try:
        return service.update_navigation(incident_id, body.model_dump(mode="json"))
    except IncidentError as exc:
        return _refusal(request, exc)


@router.post("/v2/incidents/{incident_id}/navigation/arrive", operation_id="postIncidentNavigationArrive",
             summary="Record arrival: tracking stops and the arrival time is kept")
async def post_navigation_arrive(request: Request, incident_id: IncidentId, body: ArriveWrite,
                                 service: Service) -> Any:
    try:
        return service.arrive(incident_id, body.model_dump(mode="json"))
    except IncidentError as exc:
        return _refusal(request, exc)


@router.get("/v2/incidents/{incident_id}/handover", operation_id="getIncidentHandover",
            summary="Structured handover JSON with three views and a copyable text rendering")
async def get_handover(request: Request, incident_id: IncidentId, service: Service) -> Any:
    try:
        return build_handover(service.get(incident_id))
    except IncidentError as exc:
        return _refusal(request, exc)


@router.post("/v2/incidents/{incident_id}/pre-arrival-notification", operation_id="postIncidentPreArrival",
             summary="MOCK pre-arrival notification (mock mode only; not offered in real mode)",
             responses={503: {"description": "PROVIDER_UNAVAILABLE (not offered in real mode)"}})
async def post_pre_arrival(request: Request, incident_id: IncidentId, service: Service) -> Any:
    try:
        return service.pre_arrival(incident_id)
    except IncidentError as exc:
        return _refusal(request, exc)


@router.post("/v2/incidents/{incident_id}/close", operation_id="postIncidentClose",
             summary="Close the incident with a reason. The record is kept.")
async def post_close(request: Request, incident_id: IncidentId, body: CloseWrite, service: Service) -> Any:
    try:
        return service.close(incident_id, body.model_dump(mode="json"))
    except IncidentError as exc:
        return _refusal(request, exc)
