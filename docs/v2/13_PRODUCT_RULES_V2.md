# Golden Hour 2.0: product rules and engineering master plan (PROPOSED SPECIFICATION, FROZEN FOR REVIEW)

- **Status:** proposed specification. Frozen for review, not implemented. Not clinically approved. No clinician has reviewed this document.
- **Frontend:** frozen. Nothing in this document authorises frontend work.
- **Prototype only:** not for real emergencies until the approvals in section 15 are recorded.
- **Source basis:** the project owner's review of `config/rules.yaml`, the Python and TypeScript selection engines, `docs/clinical_review.md` and the OSRM routing implementation. Claims below that come from outside the repository are marked as **reported** until verified in this repository.
- **Relation to other documents:** this replaces the single-file rule model in `config/rules.yaml` with separate rule sets (section 4). Clinical draft decisions are in `docs/v2/clinical/CLINICAL_SPEC_DRAFT.md`.

## 1. Product principles (priority order)

1. **Safety of the patient and bystanders.** Avoid creating additional emergencies.
2. **Emergency service coordination.** Contact 108 or 112 without waiting for AI.
3. **Understanding the situation.** Collect observations without guessing a diagnosis.
4. **Appropriate treatment capability.** Identify facilities relevant to the patient's needs.
5. **Time and accessibility.** Evaluate realistic road-network travel estimates.
6. **Hospital readiness.** Account for known outages, schedules and uncertainty.
7. **Professional decision and handover.** Support the ambulance team and the receiving hospital.

The goal is to reduce avoidable delay in reaching **appropriate emergency care**. Minimising travel time to any hospital is not the goal.

## 2. Road and ambulance routing

### 2.1 Legal context (reported, not yet verified in this repository)

The project owner reports that Motor Vehicles (Driving) Regulations, 2017, Regulation 27 (Ministry of Road Transport and Highways) gives designated emergency vehicles priority and conditional exceptions to some traffic restrictions, including one-way restrictions, in utmost emergencies. The exceptions are conditional, the driver remains responsible for safety, and police directions still apply.

**Action:** obtain and cite the gazette text in `docs/v2/10_DATA_LICENCES.md` or a new legal note before any rule depends on it.

### 2.2 Road conditions

| Condition | Ordinary vehicle | Ambulance-assisted workflow |
|---|---|---|
| One-way street | Restriction applies | Legal exceptions may exist; defer to authorised crew. Do not assume permission. |
| No-entry road | Restriction applies | Do not assume permission |
| Traffic signals | Normal rules | Account for emergency priority without predicting unsafe manoeuvres |
| Congestion | Normal | Use verified traffic information if integrated; otherwise disclose its absence |
| Narrow streets | Vehicle access required | Consider ambulance dimensions and physical access |
| Road closure | Avoid | Avoid unless authorities provide a verified accessible route |
| Closed railway crossing | Blocked | Blocked |
| Flooded road | Avoid | Avoid |
| Police diversion | Follow police | Follow police |
| Official green corridor | Normal rules | Use verified coordination information if available |

A legal exception does not prove that a road is physically safe or accessible.

### 2.3 Routing architecture

- Keep standard legal road routing for both modes as the baseline.
- Do not disable one-way restrictions globally in OSRM. Do not inflate ambulance speeds. Both produce unreliable estimates and unsafe navigation.
- Design an interface for future authenticated EMS routing information (closures, corridors, crew-confirmed access). Nothing in the prototype claims that this data exists.
- Current routing evidence (`data/raw/derived/m1_osrm_reachability_phase2.json`) is ordinary car-profile estimates, not measured ambulance travel times.

## 3. Emergency lifecycle

The design covers the whole incident, not only the drive to hospital:

1. **Incident occurs.** Severity and patient count may be unknown.
2. **Assistance requested.** 108 or 112 is contacted; location and immediate concerns are communicated.
3. **Information collection.** Observations, GPS, time and circumstances are recorded.
4. **Parallel preparation.** Candidate hospitals, documented capabilities, schedules and routes are retrieved.
5. **Professional assessment.** The EMT or coordinator assesses the patient and confirms the transport strategy.
6. **Transport.** Ambulance-assisted (Way 1) or alternative transport advised by EMS (Way 2), with navigation.
7. **Hospital preparation.** Authorised pre-arrival communication, when it exists.
8. **Arrival and treatment.** Handover, possible further referral, and end of tracking.

Tamil Nadu's TAEI programme already covers triage, pre-arrival communication and stabilisation before referral (reported; to be cited from the programme documents). Golden Hour complements it.

## 4. Rule-set architecture

Replace the single `config/rules.yaml` with separate, versioned rule sets. Each has an owner and a status.

| Rule set | Responsibility | Can be implemented now? |
|---|---|---|
| `scene_safety.yaml` | Initial reporting and safety | Yes (engineering) |
| `observations.yaml` | What may be collected | Yes (vocabulary); mappings need clinical approval |
| `assessment.yaml` | Clinician-reviewed assessment logic | **No, clinical approval first** |
| `care_requirements.yaml` | Patient-specific service requirements | **No, clinical approval first** |
| `capabilities.yaml` | Hospital service definitions | Yes (definitions); requirements need approval |
| `availability.yaml` | Schedules, outages, evidence freshness | Yes |
| `referral.yaml` | Candidate evaluation | Mechanics yes; protocol choices need approval |
| `transport.yaml` | Way 1 and Way 2 transitions | Yes |
| `routing.yaml` | Navigation and routing constraints | Yes |
| `guidance.yaml` | Approved bystander guidance | **No, clinical approval first** |
| `handover.yaml` | Medical information sharing | Yes (structure); content needs approval |
| `ai_safety.yaml` | LLM and speech restrictions | Yes |
| `fallback.yaml` | Network, GPS, API and data failures | Yes |
| `privacy.yaml` | Patient and location protection | Yes |

Rules that make clinical decisions stay in demo mode until approved.

## 5. Scene safety and reporting (SC rules)

| ID | Rule |
|---|---|
| SC-01 | Emergency contact is reachable from every emergency screen. |
| SC-02 | Never delay emergency contact to collect observations. |
| SC-03 | No registration, identity document or payment is required. |
| SC-04 | Incomplete reports and unknown patient counts are supported. |
| SC-05 | The original accident location is recorded separately from the moving device location. |
| SC-06 | Manual location and landmark entry are available when GPS fails. |
| SC-07 | Reported environmental hazards are communicated to emergency services. |
| SC-08 | Bystanders are never asked to approach an unsafe scene. |
| SC-09 | Photographs or videos of injured people are never required. |
| SC-10 | The AI never declares a patient deceased. |

The application is useful immediately, even if the user cannot answer any medical question.

## 6. Observations and assessment (PA rules)

Three separate dimensions, not one Red/Yellow/Green label:

- **Urgency:** how urgently professional assessment is needed.
- **Care needs:** which medical capabilities are relevant.
- **Certainty:** how reliable and complete the information is.

Two patients with the same urgency may need different hospital services.

Observation categories: responsiveness (bystander-reported), breathing (reported concern), injury location, visible signs (as reported by the witness), accident circumstances, multiple injuries (independent records per region), approximate age group and relevant known circumstances, changes over time, and uncertainty.

Clinical reviewers decide which findings trigger which protocols. Software must not invent those mappings.

| ID | Rule |
|---|---|
| PA-01 | Unknown does not mean absent. |
| PA-02 | A bystander's observation is not a diagnosis. |
| PA-03 | Reported severity is not professionally assessed severity. |
| PA-04 | Multiple patients have independent records. |
| PA-05 | Multiple patients trigger coordination requirements, not automatically identical classifications. |
| PA-06 | Bystanders are never asked to test whether an injured person can stand or walk. |
| PA-07 | Ability to speak is not evidence of safety. |
| PA-08 | A correction invalidates outdated referral calculations. |
| PA-09 | Contradictions are preserved, not silently resolved. |
| PA-10 | Approved professional assessment takes precedence over AI extraction. |

Users may report observations in any order. The AI extracts information from natural speech rather than forcing a fixed question sequence. Each extracted observation keeps its source, time and confidence.

## 7. Hospital knowledge base (DB rules)

### 7.1 Five dimensions per resource

For each service (example: CT scanning):

| Dimension | Example |
|---|---|
| Existence | Documented |
| Operating schedule | 24 hours |
| Current operational status | Unknown |
| Latest verification | Timestamp |
| Source | Hospital or official registry |

These are separate facts. A website saying a scanner exists does not establish that it works now.

### 7.2 Grouped capabilities

Some services depend on several resources (for example, emergency surgery needs equipment, a specialist team, anaesthesia and theatre availability). The dataset records grouped capabilities and documented dependencies. The exact combinations required for each injury come from approved clinical protocols.

### 7.3 Data rules

| ID | Rule |
|---|---|
| DB-01 | Every hospital has a stable unique identifier. |
| DB-02 | All 38 districts are supported without district-boundary search restrictions. |
| DB-03 | Consequential capability claims keep their source evidence. |
| DB-04 | Equipment is never inferred from hospital designation. |
| DB-05 | Present specialist availability is never inferred from a department existing. |
| DB-06 | Documented, absent, unknown and conflicting capabilities are distinct states. |
| DB-07 | Operating schedules are evaluated at estimated arrival time. |
| DB-08 | Expired availability confirmations become stale, not available. |
| DB-09 | A confirmed outage overrides older availability records. |
| DB-10 | Unusable coordinates are excluded from routing but the hospital stays in the directory. |
| DB-11 | Scheme membership does not establish treatment suitability. |
| DB-12 | Restricted source data is not published without redistribution permission. |

Hospitals just across a neighbouring-state border may be relevant to an incident inside Tamil Nadu. Include them in professional decision support where referral protocols permit. Their data must come from a licensed source.

## 8. Hospital selection

### 8.1 No single weighted score

A weighted score of level, distance and equipment can prefer a close hospital that lacks an essential service. Selection is a staged, constraint-based process:

1. Patient observations (structured, timestamped).
2. Approved care profile (mandatory and preferred capabilities). **Pending clinical approval.**
3. Candidate discovery (statewide spatial search).
4. Capability evaluation (documented match, missing, unknown).
5. Readiness evaluation (schedules, outages, evidence freshness).
6. Road routing (reachability and travel estimates).
7. Protocol-aware comparison (direct care and stabilisation options where a protocol defines them).
8. Recommendation package (primary candidate and up to two alternatives).
9. Professional confirmation (authorised destination and transport strategy).

### 8.2 Progressive search and the old distance threshold

- Do not restrict discovery to a fixed medical cut-off. Expand the search progressively when no suitable facility is found. Engineering limits may control query cost, but the output must state when a search is incomplete.
- **Unresolved research question:** a historical, non-government reproduction of NK-48 guidance (reported) mentions a 20–30 km range and stabilisation-first referral. The project owner could not authenticate it against the current government order. It is neither permanently enforced nor permanently rejected. It stays on the research list (`docs/v2/clinical/CLINICAL_SPEC_DRAFT.md`, CQ-01).

### 8.3 Candidate eligibility states

| State | Meaning |
|---|---|
| `DOCUMENTED_MATCH` | Required capabilities are documented |
| `CONFIRMATION_REQUIRED` | Relevant capability or readiness information is incomplete |
| `INCOMPATIBLE` | A mandatory capability is documented as absent |
| `CURRENTLY_UNAVAILABLE` | A relevant interruption is confirmed |
| `UNREACHABLE` | Routing cannot find an accessible route |
| `NOT_ASSESSED` | Insufficient patient or facility information |

Unknown facilities may remain discoverable for professional verification, but are never shown as confirmed matches. Each candidate carries its evidence and uncertainty.

### 8.4 Synthetic illustration (not a referral rule)

Hypothetical requirements A, B and C. Hospitals A to E with travel times 5, 12, 18, 24 and 9 minutes respectively. Hospital A lacks B. Hospital B matches but readiness is unknown. Hospitals C and D match with confirmed readiness in simulation. Hospital E has a confirmed outage. The nearest hospital is not necessarily compatible, and the nearest compatible one may have unconfirmed readiness. An approved protocol turns these facts into a destination priority.

## 9. Direct care versus stabilisation first

Sample fixture (historical test data, not clinical): H003 (Level 2) at 5 minutes; H001 (Level 1) at 22 minutes.

- **Option A, direct referral:** incident to H001, 22 minutes.
- **Option B, stabilise then transfer:** incident to H003, 5 minutes, then H003 to H001 (transfer time not yet modelled).

Neither "always Level 1" nor "always the closer hospital" is correct. Whether definitive care is sooner depends on treatment suitability and any transfer, which no approved rule defines yet.

**Decision carried forward:** build support for comparing both strategies. Activate clinical selection between them only through approved protocols or professional instruction. The software must not assume that reaching any hospital sooner equals reaching definitive care sooner.

## 10. Way 1 and Way 2

An unavailable ambulance and an ambulance whose availability is unknown are different states.

| Situation | Behaviour |
|---|---|
| Emergency services not yet contacted | Prioritise emergency contact |
| Call initiated | Do not claim successful dispatch |
| Ambulance reportedly dispatched | Prepare handover information |
| Ambulance delayed | Maintain emergency coordination |
| Availability unknown | Do not assume unavailable |
| EMS advises alternative transport | Enable Way 2 |
| Ambulance arrives during Way 2 | Support professional handover |
| Patient condition changes | Request professional reassessment |
| Destination overridden by authorised person | Follow the authorised destination |
| Patient arrives | Present handover and stop tracking |

The application never independently decides that a patient may be transported privately.

- **Way 1:** the EMT receives observations, uncertainties, compatible candidates, road travel estimates and capability evidence. The driver receives the confirmed destination and navigation. The driver does not operate the questionnaire while driving.
- **Way 2:** full-screen map, continuous foreground GPS, authorised destination, route geometry, ETA, emergency contact access and a handover card. Ordinary vehicles do not gain ambulance privileges.

## 11. Navigation (RT rules)

| ID | Rule |
|---|---|
| RT-01 | ETA uses road-network routing, not aerial distance. |
| RT-02 | Route to the hospital emergency entrance when known. |
| RT-03 | Respect physical restrictions and inaccessible roads. |
| RT-04 | Distinguish opposite carriageways on divided highways. |
| RT-05 | Consider GPS accuracy before choosing a road segment. |
| RT-06 | Support cross-district and border-area routes. |
| RT-07 | No unsupported ambulance speed multipliers. |
| RT-08 | No global removal of traffic restrictions. |
| RT-09 | Show whether an estimate includes live traffic. |
| RT-10 | Recalculate after meaningful deviation. |
| RT-11 | Never silently change the selected hospital. |
| RT-12 | Show "ETA unavailable" when no valid routing estimate exists. |
| RT-13 | Detect stale GPS. |
| RT-14 | During disconnection, keep the previous route and mark its age. |
| RT-15 | Stop tracking when the incident ends. |

Scenarios: divided highway (accessible route, not straight line), restricted entrance (verified emergency entrance), unpaved rural road (mapped access), mountain road (actual geometry), congestion (verified traffic or disclosed absence), flood or landslide (verified closure), road works (recalculate on reliable update), poor GPS near parallel roads (no unjustified snapping), screen locked (detect suspended tracking), unreachable destination (show the limitation and seek professional alternatives).

## 12. AI rules

Models are unchanged: Saaras V4 (speech-to-text), Haiku 5.5 (understanding), Bulbul V4 Flash (text-to-speech). The model extracts observations, calls controlled services and explains results. It does not decide destinations.

| ID | Rule |
|---|---|
| AI-01 | Preserve the meaning of Tamil and Tanglish speech. |
| AI-02 | Confirm uncertain medically important observations. |
| AI-03 | Never reverse a negation or turn uncertainty into certainty. |
| AI-04 | Never invent hospital capabilities or availability. |
| AI-05 | Never produce an unsupported ETA. |
| AI-06 | Never override the deterministic referral engine. |
| AI-07 | Retrieve reviewed first-aid guidance; never invent procedures. |
| AI-08 | Ask short questions and do not repeat known information. |
| AI-09 | Support interruption and cancellation of outdated responses. |
| AI-10 | Provide manual input when speech fails. |
| AI-11 | Validate every structured model output against a schema. |
| AI-12 | Keep patient data separate from model instructions. |

Users may speak imperfectly, repeat, switch languages, correct earlier answers or be interrupted. The system handles each naturally.

## 13. First aid and handover

- First-aid content lives in a dedicated approved repository with applicability conditions, exclusions, language variants, sources and review status. It never depends on what the model can plausibly generate.
- Without approved guidance for a situation, direct the user to emergency-service instructions.

| Recipient | Information |
|---|---|
| Bystander | Emergency contact, approved guidance, incident summary |
| Ambulance driver | Confirmed destination, navigation, verified hospital contact |
| EMT | Observations, timestamps, corrections, uncertainties |
| Receiving doctor | Professional assessment, arrival estimate, handover context |
| Emergency coordinator | Incident location, patient count, transport status, referral evidence |

Tamil Nadu's 108 service includes trained EMTs who give prehospital care (reported; to be cited). The product supports them. It does not assume the driver makes clinical decisions.

Actual pre-arrival notifications require institutional authorisation and an acknowledged channel. Until then they stay simulated.

## 14. Scenario testing

Maintain a scenario registry covering:

- **Accident:** single or multiple patients, unknown count, inaccessible scene.
- **Patient information:** incomplete, changing, conflicting, communication barriers.
- **Geography:** urban, remote, hill, highway, district border, state border.
- **Hospitals:** missing equipment, unknown capability, specialist unavailable, conflicting records.
- **Time:** day, midnight, closure before arrival, expired confirmation.
- **Referral:** direct care, professional stabilisation-first, no eligible facility.
- **Transport:** arrived, delayed, unavailable, unknown, authorised alternative.
- **Roads:** one-way, divided, verified closure, inaccessible entrance.
- **GPS:** denied, inaccurate, stale, lost.
- **Connectivity:** none, slow, intermittent.
- **AI:** misrecognition, timeout, malformed output, cancelled turn.
- **Navigation:** deviation, authorised destination change, arrival.
- **Privacy:** unauthorised access, expired sharing links, terminated tracking.
- **Data:** invalid dataset, broken evidence references, unsupported licence.
- **Integration:** version mismatch, failed pack rebuild, Python–TypeScript disagreement.

**Clinical tests** must be separated from **engineering tests**. Passing software tests shows implementation consistency only. It does not show that the medical rules are correct.

## 15. Approvals needed before real use

| Item | Owner | Status |
|---|---|---|
| Clinical assessment and care-profile mappings | Named emergency clinician | Not assigned |
| Stabilise-first versus direct-care protocol | Named clinician | Open (section 9, CQ-02) |
| Distance research question (NK-48 20–30 km) | Clinician and legal review | Open (section 8.2) |
| Routing legal basis (MV Regulation 27) | Legal review | Reported, not verified |
| First-aid content | Clinician | Not approved |
| Pre-arrival communication | Institution | Not authorised |
| Data redistribution | Licence holders | Blocked (`docs/v2/10_DATA_LICENCES.md`) |

## 16. Current working-tree engine change versus this specification

**Resolved 2026-12-19:** the proposed resolution below was implemented. See `docs/v2/14_ENGINE_PLAN.md`.


The uncommitted change from the previous step removed `red_l1_max_km` and made Red selection pick the nearest Level 1 by road estimate, with a stabilise hospital chosen first when it is reached sooner.

This conflicts with section 9. The sooner-by-time comparison is a clinical protocol choice that the specification reserves for approved protocols. Under it, P0420F now starts at H003 rather than H001.

**Proposed resolution, awaiting the project owner's decision:**
- Keep the removal of the distance threshold.
- Stop automatic stabilise-first selection. Present a stabilisation option as an alternative with its times, clearly labelled as requiring protocol approval.
- Until then, Red keeps Level 1 as the primary recommendation.

No further engine change is made until that decision is recorded.

## 17. Implementation phases (not started)

Phases are ordered by dependency. Independent items may run in parallel.

- **Phase 1, specification:** audit every existing rule; separate engineering from clinical rules; complete the rule-set drafts; resolve contract and schema implications. *This document is the Phase 1 draft.*
- **Phase 2, hospital knowledge base:** per-hospital capability schema; evidence, schedule and availability semantics; connect the statewide normalised dataset.
- **Phase 3, referral engineering:** capability eligibility and progressive search; direct and staged representations; uncertainty-aware comparison; preserve the v1 regression baseline.
- **Phase 4, routing and transport:** verify OSRM infrastructure; standard routing and provenance; ambulance integration boundaries; transport-state validation and navigation APIs.
- **Phase 5, intelligence and safety:** observation extraction validation; approved-guidance retrieval interface; handover contracts; fallback and privacy rules.
- **Phase 6, verification:** synthetic scenario fixtures; rebuild packs through the official pipeline; update versions and manifest hashes; run Python, TypeScript, API and CI tests; document unresolved clinical and institutional dependencies.

Phases 2 to 6 wait for the specification to be frozen and for the decision in section 16.
