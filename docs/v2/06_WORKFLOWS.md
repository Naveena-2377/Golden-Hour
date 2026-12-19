# Golden Hour 2.0 — Defined workflows (prototype)

Source: Member 1 plan, shared specification items 6 and 7, and work packages M1-06 to M1-08. This document is the product flow. The design reference images show layout only; they are not a workflow source.

Status: prototype. No clinical or operational reviewer exists for this build. Assessment rules are MOCK RULE, NOT CLINICAL. Every screen that states a hospital capability, a readiness state or a route time must carry its evidence status (section 7).

## 0. Standing rules (apply on every screen)

- Call 108 (and any emergency number) is always reachable. It is never gated by login, network, permission, voice or any other step.
- In this prototype, Call 108 never dials a real number. It opens a simulation popup: "This is a simulation. Calling 108 will connect to the real emergency service once Golden Hour is scalable and authorised." The user closes it with "Understood".
- The engine never authorises transport. `destination_authorized` is always false. Only a recorded EMS or professional instruction changes the destination.
- No LLM diagnosis and no model-generated clinical instruction. The model extracts observations only, and the user confirms critical ones.
- Calling 108 is not confirmation that an ambulance was dispatched.
- The client never sends care requirements; the server recomputes the care profile.
- Unknown is shown as unknown, never as absent or present.

## 1. Entry

1. **Home.** Landing hero, "Start emergency assistance", Call 108, Find Hospitals. Language chip (English, Tamil, Tanglish).
2. Pressing Start creates an incident (versioned state, dataset version, rules version). Location permission is requested here, not at app open. If denied, the user enters a manual landmark.

## 2. Incident capture

3. **Contact status.** "I'm with the patient" / "I'm reporting for someone else" / "I'm not with the patient". This decides who is the reporter in the handover.
4. **Location.** Two values are kept separately:
   - the original incident location (GPS fix or manual landmark, timestamped);
   - the moving location (live GPS, used only during navigation).
5. **Preferred language** for prompts and the handover.
6. **Patients.** One or more patients per incident (up to 20). Observations belong to one patient.

## 3. Assessment (voice or manual)

7. Voice is the primary input: microphone, live transcript, observation proposals. The user confirms each critical observation. Text and manual form are always available; if the voice provider is down, the manual path works unchanged.
8. Each observation has a status: reported, confirmed, unknown, conflicting (the contract's values). A correction is a new revision of the observation, not a status; stale revisions are rejected.
9. The server runs the approved rule (mock in this build) and returns one of: `insufficient_information` (with the next question), or a care profile. Unanswered questions stay unknown; they are never treated as negative answers.

## 4. Referral

10. The server returns the primary candidate and at most two backups, each with: reasons, evidence IDs, warnings, road ETA (or "ETA unavailable"), and the dataset and rules versions.
11. Candidate exclusions are shown in plain words: capability absent, capability unknown, conflicting evidence, known outage until a time, route unavailable.
12. If no candidate is eligible, the result is `no_eligible_candidate`, with a professional-review message and Call 108 visible. The app never invents a hospital.
13. Fewer than three candidates is allowed and shown as such.

## 5. Transport path — the user chooses one

### Way 1 — Ambulance workflow

14. **Status.** The user reports the ambulance status: requested, reported as on the way, arrived, or not known. Each status records its source as user-reported. Only an EMS confirmation is labelled EMS-confirmed. Do not label a user-reported instruction as authenticated EMS confirmation.
15. **Candidates.** Show the referral candidates (up to three), with reasons, evidence, ETA and unknown readiness. The user can pick a backup.
16. **Handover views** built from the same structured incident state:
    - ambulance team: route and ETA, patient count, location;
    - driver: route, destination entrance, call-back action;
    - receiving clinician: observations, confirmed/unknown markers, uncertainties.
17. **Corrections.** Corrected observations are applied to every view at once; the revision number is shown.
18. **Destination override.** EMS or a professional may change the destination. The app records who gave the instruction and the time. The engine cannot change it.
19. Mock pre-arrival notification is allowed only when clearly labelled MOCK. No real dispatch or hospital receipt claim.

### Way 2 — Live navigation workflow

20. **Precondition.** Live navigation starts only after EMS advice is recorded (who advised, time) and the destination is confirmed. Without it the button is disabled and the reason is shown.
21. **Tracking.** Foreground PWA tracking with the device GPS. The map shows the live fix with accuracy radius, the original incident marker, the hospital entrance, backups, route, remaining distance and ETA.
22. **Route and ETA.** Road estimates from the routing service only. If routing is down, the cached route is shown with its timestamp, and the ETA reads "ETA unavailable". A straight-line distance is never shown as an ETA. No live-traffic claim.
23. **Deviation.** The route refreshes to the same destination after debounce. Changing the hospital requires a renewed EMS confirmation, recorded as in step 18.
24. **Warnings.** Stale GPS (fix older than 15 s), low accuracy (over 50 m), permission lost, network lost. Each is visible and states what still works.
25. **Arrival.** On arrival the app stops tracking, shows the handover, and records arrival time. Tracking stops when the navigation screen closes.
26. **Fallbacks.** External navigation app with the destination coordinates. Browser suspension or a locked screen can stop GPS; the screen says so.

## 6. Handover and close

27. The handover is a structured summary (incident, patients, observations with status, destination, backups, instructions given and by whom, versions). It can be copied or shown on the device. It is not sent to any hospital system in this build.
28. Closing an incident requires a reason and keeps the record. The record is never deleted from the audit trail.

## 7. Evidence labels (required wherever a hospital is shown)

| Label | Meaning | Where it may appear |
|---|---|---|
| Documented in source | A registry or scheme source lists this capability or service | Recommendation reasons, with source name and date |
| Unknown | No evidence either way | Shown in grey, never as absent |
| Conflicting | Sources disagree | Shown with both sources |
| Demo data | Synthetic or prototype data | Required chip on any screen using demo data |
| Live status | Not available in this build | Never shown as a live status |

## 8. What this workflow does not do

- Does not dispatch ambulances or confirm receipt at a hospital.
- Does not show live bed, blood, staff or equipment availability.
- Does not treat calling 108 as dispatch.
- Does not make clinical decisions. Assessment rules are demo rules labelled MOCK RULE, NOT CLINICAL.
- Does not promise offline routing or locked-screen GPS.
