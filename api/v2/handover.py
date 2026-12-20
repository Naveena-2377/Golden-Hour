"""Medical handover summary (WS4). Owner: M2 backend, prototype.

One structured JSON summary is built from the incident view: incident, patients, observations with status,
destination, backups, instructions and who gave them, and versions. Three views (ambulance team, driver,
receiving clinician) are cut from the same facts block, so a correction changes every view at once. Each view
carries the same summary digest and the incident revision.

No generated clinical text: every value, status, time and instruction comes from recorded state. Unknown is
shown as UNKNOWN and never as absent. Nothing here is sent to a hospital system in this build.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

HANDOVER_VERSION = "1"
PROTOTYPE_NOTE = "Prototype handover from recorded incident state. Not a clinical assessment. Not sent to any hospital."

MARKERS = {
    "confirmed": "CONFIRMED",
    "reported": "REPORTED (not confirmed)",
    "unknown": "UNKNOWN (not answered; not treated as absent)",
    "conflicting": "CONFLICTING (sources disagree)",
}
ROUTE_UNAVAILABLE = {"state": "unavailable", "reason": "no road estimate recorded"}


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _name(candidate: dict[str, Any]) -> str:
    hospital_name = candidate.get("hospital_name") or candidate.get("name") or {}
    if isinstance(hospital_name, dict):
        return str(hospital_name.get("en") or candidate.get("hospital_id", ""))
    return str(hospital_name)


def _instruction_for(view: dict[str, Any], destination: dict[str, Any]) -> dict[str, Any] | None:
    index = destination.get("instruction_index")
    if index is None:
        return None
    instructions = view.get("instructions") or []
    if index >= len(instructions):
        return None
    record = instructions[index]
    return {
        "given_by": record["given_by"],
        "role": record["role"],
        "source": record["source"],
        "given_at": record["given_at"],
    }


# Candidate statuses. primary and backup come from a result with clinical rules approved. ranked_not_approved is
# decision support only (clinical rules not approved): no primary is designated and nothing is a destination.
# ranked_unrouted is a ranked candidate with no road ETA when rules are approved.
CANDIDATE_STATUSES = ("primary", "backup", "ranked_not_approved", "ranked_unrouted")


def _referral_candidates(view: dict[str, Any]) -> list[dict[str, Any]]:
    """Every unique candidate the referral returned (primary, backups and ranked candidates), with its status.

    One hospital appears once, with the status from the first referral result that lists it.
    """
    seen: dict[str, dict[str, Any]] = {}
    candidates = view.get("candidates") or {}
    for item in candidates.get("items", []):
        result = item["result"]
        primary = result.get("primary")
        ranked_status = "ranked_not_approved" if result.get("clinical_rules") == "not_approved" else "ranked_unrouted"
        ordered = ([("primary", primary)] if primary else []) + [
            ("backup", b) for b in result.get("backups", [])
        ] + [(ranked_status, c) for c in (result.get("candidates") or [])]
        for status, cand in ordered:
            hid = cand["hospital_id"]
            seen.setdefault(hid, {
                "hospital_id": hid,
                "name": _name(cand),
                "status": status,
                "rank": status,
                "road_estimate": {
                    "state": "available",
                    "source": "referral",
                    "duration_s": cand["route"]["duration_s"],
                    "distance_m": cand["route"]["distance_m"],
                    "eta_at": cand["route"]["estimated_arrival_at"],
                },
                "referral_incident_revision": item["incident_revision"],
                "stale": item["stale"],
            })
    return list(seen.values())


def _designation(view: dict[str, Any], candidates: list[dict[str, Any]]) -> dict[str, Any]:
    """Whether the referral designated a primary, and the plain statement the handover prints."""
    rules: list[str] = []
    for item in (view.get("candidates") or {}).get("items", []):
        value = item["result"].get("clinical_rules")
        if value is not None and value not in rules:
            rules.append(value)
    primary_designated = any(c["status"] == "primary" for c in candidates)
    if not rules:
        clinical_rules = None
        statement = "Clinical rules status not recorded. No primary designation is shown."
    else:
        clinical_rules = rules[0] if len(rules) == 1 else "mixed"
        if clinical_rules == "not_approved":
            statement = ("No primary designated: clinical rules are not approved. Ranked candidates are decision "
                         "support only and are not a destination.")
        elif primary_designated:
            statement = "Primary designated by the referral engine (clinical rules approved)."
        else:
            statement = "No primary designated by the referral engine."
    return {
        "clinical_rules": clinical_rules,
        "primary_designated": primary_designated,
        "statement": statement,
    }


def _road_estimate(view: dict[str, Any], destination: dict[str, Any] | None,
                   candidates: list[dict[str, Any]]) -> dict[str, Any]:
    nav = view.get("navigation")
    if nav is not None and nav.get("eta", {}).get("state") == "available":
        eta = nav["eta"]
        return {"state": "available", "source": "live_navigation", "duration_s": eta["duration_s"],
                "distance_m": eta["distance_m"], "eta_at": eta["eta_at"]}
    if destination is not None:
        for cand in candidates:
            if cand["hospital_id"] == destination["hospital_id"]:
                return cand["road_estimate"]
    if nav is not None and nav.get("eta"):
        return {"state": "unavailable", "source": "live_navigation", "reason": nav["eta"].get("reason")}
    return dict(ROUTE_UNAVAILABLE)


def _uncertainties(view: dict[str, Any], destination: dict[str, Any] | None,
                   road: dict[str, Any], candidates_state: str, designation: dict[str, Any]) -> list[str]:
    items: list[str] = []
    patients = view.get("patients", [])
    if not patients:
        items.append("No patients recorded.")
    for patient in patients:
        observations = patient["observations"]
        pid = patient["patient_id"]
        unknown = [o["code"] for o in observations if o["status"] == "unknown"]
        conflicting = [o["code"] for o in observations if o["status"] == "conflicting"]
        reported = [o["code"] for o in observations if o["status"] == "reported"]
        if unknown:
            items.append(f"{pid}: {len(unknown)} unknown observation(s): {', '.join(sorted(unknown))}.")
        if conflicting:
            items.append(f"{pid}: {len(conflicting)} conflicting observation(s): {', '.join(sorted(conflicting))}.")
        if reported:
            items.append(f"{pid}: {len(reported)} reported, not confirmed: {', '.join(sorted(reported))}.")
    if destination is None:
        items.append("No destination confirmed.")
    if not designation["primary_designated"] and designation["clinical_rules"] is not None:
        items.append("No primary designated.")
    if road.get("state") != "available":
        items.append("Road ETA unavailable.")
    ems = view.get("transport", {}).get("ems_status")
    if ems is None:
        items.append("Ambulance status not recorded.")
    elif ems["status"] == "not_known":
        items.append("Ambulance status not known.")
    location = view.get("original_location") or {}
    if location.get("source") == "manual":
        items.append("Original location is a manual landmark.")
    accuracy = location.get("accuracy_m")
    if location.get("source") == "gps" and (accuracy is None or accuracy > 50):
        items.append("Original GPS accuracy is low or not reported.")
    if candidates_state == "unavailable":
        items.append("Referral service not configured. No candidates are shown.")
    elif candidates_state == "not_requested":
        items.append("No referral result recorded for this incident.")
    if view.get("closed"):
        items.append(f"Incident closed: {view['closed']['reason']}.")
    return items


def _facts(view: dict[str, Any]) -> dict[str, Any]:
    patients = [
        {
            "patient_id": p["patient_id"],
            "age_group": p["age_group"],
            "observations": [
                {
                    "observation_id": o["observation_id"],
                    "code": o["code"],
                    "value": o["value"],
                    "status": o["status"],
                    "marker": MARKERS[o["status"]],
                    "source": o["source"],
                    "observed_at": o["observed_at"],
                    "revision": o["revision"],
                }
                for o in p["observations"]
            ],
        }
        for p in view.get("patients", [])
    ]
    dest = view.get("destination")
    destination = None
    if dest is not None:
        destination = {
            "hospital_id": dest["hospital_id"],
            "name": dest["name"],
            "selection": dest["selection"],
            "rank": dest.get("rank"),
            "selected_at": dest["selected_at"],
            "coordinates": dest.get("coordinates"),
            "entrance_coordinates": dest.get("entrance_coordinates"),
            "instruction": _instruction_for(view, dest),
            "destination_authorized": False,
        }
    candidates = _referral_candidates(view)
    backups = [c for c in candidates if destination is None or c["hospital_id"] != destination["hospital_id"]]
    designation = _designation(view, candidates)
    road = _road_estimate(view, destination, candidates)
    nav = view.get("navigation")
    navigation = None
    if nav is not None:
        navigation = {
            "state": nav["state"],
            "started_at": nav["started_at"],
            "arrived_at": nav.get("arrived_at"),
            "route_state": nav.get("route_state"),
            "route_timestamp": (nav.get("route") or {}).get("route_timestamp"),
            "eta": nav["eta"],
            "reroute_count": nav.get("reroute_count", 0),
            "warnings": [w["code"] for w in nav.get("warnings", [])],
        }
    candidates_state = (view.get("candidates") or {}).get("state", "not_requested")
    facts = {
        "incident": {
            "incident_id": view["incident_id"],
            "status": view["status"],
            "contact_status": view["contact_status"],
            "reporter_contact": view.get("reporter_contact"),
            "language": view["language"],
            "created_at": view["created_at"],
            "closed": view.get("closed"),
        },
        "versions": {
            "dataset_version": view["versions"]["dataset_version"],
            "rules_version": view["versions"]["rules_version"],
            "incident_revision": view["revision"],
        },
        "location": {
            "original": view["original_location"],
            "last_fix": view.get("moving_location"),
        },
        "patient_count": len(patients),
        "patients": patients,
        "transport": {
            "path": view["transport"]["path"],
            "ems_status": view["transport"]["ems_status"],
            "transport_advice": view["transport"]["transport_advice"],
        },
        "destination": destination,
        "candidates": candidates,
        "candidate_designation": designation,
        "backups": backups,
        "instructions": view.get("instructions", []),
        "road_estimate": road,
        "navigation": navigation,
        "uncertainties": _uncertainties(view, destination, road, candidates_state, designation),
    }
    return facts


def _ambulance_view(facts: dict[str, Any]) -> dict[str, Any]:
    dest = facts["destination"]
    return {
        "view": "ambulance_team",
        "route": {"destination": dest["name"] if dest else None},
        "route_eta": facts["road_estimate"],
        "patient_count": facts["patient_count"],
        "location": facts["location"],
        "ems_status": facts["transport"]["ems_status"],
    }


def _driver_view(facts: dict[str, Any]) -> dict[str, Any]:
    dest = facts["destination"]
    contact = facts["incident"]["reporter_contact"]
    entrance = dest.get("entrance_coordinates") if dest else None
    return {
        "view": "driver",
        "route": {
            "destination": dest["name"] if dest else None,
            "road_estimate": facts["road_estimate"],
            "route_state": (facts["navigation"] or {}).get("route_state"),
        },
        "destination_entrance": {
            "state": "recorded" if entrance else "not_recorded",
            "coordinates": entrance,
        },
        "call_back": {
            "action": "Call the reporter back",
            "contact": contact,
            "state": "recorded" if contact else "not_recorded",
        },
    }


def _clinician_view(facts: dict[str, Any]) -> dict[str, Any]:
    dest = facts["destination"]
    return {
        "view": "receiving_clinician",
        "destination": dest["name"] if dest else None,
        "patients": [
            {
                "patient_id": p["patient_id"],
                "age_group": p["age_group"],
                "observations": [
                    {"code": o["code"], "value": o["value"], "marker": o["marker"], "revision": o["revision"],
                     "observed_at": o["observed_at"]}
                    for o in p["observations"]
                ],
            }
            for p in facts["patients"]
        ],
        "uncertainties": facts["uncertainties"],
    }


def _render_text(summary: dict[str, Any]) -> str:
    facts = summary["facts"]
    inc, ver = facts["incident"], facts["versions"]
    lines = [
        "GOLDEN HOUR HANDOVER",
        PROTOTYPE_NOTE,
        f"Incident: {inc['incident_id']}  revision {ver['incident_revision']}  digest {summary['summary_digest'][:16]}",
        f"Versions: dataset {ver['dataset_version']}, rules {ver['rules_version']}",
        f"Status: {inc['status']}" + (f" (closed: {inc['closed']['reason']})" if inc["closed"] else ""),
        f"Contact: {inc['contact_status']}",
    ]
    dest = facts["destination"]
    if dest:
        lines.append(f"Destination: {dest['name']} ({dest['selection']}"
                     + (f", {dest['rank']}" if dest.get("rank") else "") + ")")
    else:
        lines.append("Destination: none confirmed")
    for record in facts["instructions"]:
        lines.append(f"Instruction: {record['kind']} to {record['hospital_id']} by {record['given_by']} "
                     f"({record['role']}, {record['source']}) at {record['given_at']}")
    lines.append(f"Designation: {facts['candidate_designation']['statement']}")
    if facts["candidates"]:
        lines.append(f"Referral candidates ({len(facts['candidates'])}):")
        for cand in facts["candidates"]:
            lines.append(f"Candidate [{cand['status']}]: {cand['name']}")
    else:
        lines.append("Referral candidates: none recorded")
    views = summary["views"]
    amb = views["ambulance_team"]
    eta = amb["route_eta"]
    lines += [
        "",
        f"--- Ambulance team (revision {ver['incident_revision']}) ---",
        f"Route: {amb['route']['destination'] or 'none confirmed'}",
        "ETA: " + (f"{eta['duration_s']} s road, arrival {eta['eta_at']}" if eta.get("state") == "available"
                   else "ETA unavailable"),
        f"Patients: {amb['patient_count']}",
        f"Original location: {_location_text(facts['location']['original'])}",
        f"Last fix: {_location_text(facts['location']['last_fix']) if facts['location']['last_fix'] else 'none'}",
    ]
    drv = views["driver"]
    entrance = drv["destination_entrance"]
    lines += [
        "",
        f"--- Driver (revision {ver['incident_revision']}) ---",
        f"Route: {drv['route']['destination'] or 'none confirmed'}",
        "Destination entrance: " + (str(entrance["coordinates"]) if entrance["state"] == "recorded"
                                   else "not recorded in the dataset"),
        "Call back: " + (f"{drv['call_back']['contact']}" if drv["call_back"]["state"] == "recorded"
                         else "reporter contact not recorded"),
    ]
    clin = views["receiving_clinician"]
    lines += ["", f"--- Receiving clinician (revision {ver['incident_revision']}) ---"]
    for patient in clin["patients"]:
        lines.append(f"Patient {patient['patient_id']} ({patient['age_group']})")
        for obs in patient["observations"]:
            value = "no value" if obs["value"] is None else obs["value"]
            lines.append(f"  - {obs['code']}: {value} [{obs['marker']}] rev {obs['revision']}")
    if not clin["patients"]:
        lines.append("No patients recorded.")
    lines += ["", "Uncertainties:"]
    lines += [f"- {item}" for item in facts["uncertainties"]] or ["- none recorded"]
    return "\n".join(lines) + "\n"


def _location_text(location: dict[str, Any]) -> str:
    if location.get("source") == "manual" and location.get("landmark"):
        return f"manual landmark: {location['landmark']}"
    lat, lon = location.get("lat"), location.get("lon")
    if lat is None or lon is None:
        return "not recorded"
    accuracy = location.get("accuracy_m")
    accuracy_text = "accuracy not reported" if accuracy is None else f"accuracy {accuracy} m"
    return f"{lat}, {lon} ({accuracy_text}, captured {location.get('captured_at')})"


def build_handover(view: dict[str, Any]) -> dict[str, Any]:
    """Structured handover from one incident view. Identical facts give an identical digest."""
    facts = _facts(view)
    digest = hashlib.sha256(_canonical(facts).encode("utf-8")).hexdigest()
    revision = view["revision"]
    views = {
        "ambulance_team": _ambulance_view(facts),
        "driver": _driver_view(facts),
        "receiving_clinician": _clinician_view(facts),
    }
    for item in views.values():
        item["incident_revision"] = revision
        item["summary_digest"] = digest
    summary: dict[str, Any] = {
        "handover_version": HANDOVER_VERSION,
        "incident_id": view["incident_id"],
        "incident_revision": revision,
        "summary_digest": digest,
        "facts": facts,
        "views": views,
        "destination_authorized": False,
    }
    return {**summary, "text": _render_text(summary)}
