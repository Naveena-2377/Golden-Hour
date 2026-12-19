# M1 Clinical review packet (DRAFT — not clinically approved)

- **Status:** DRAFT clinical review packet, prepared 2026-12-19 for a **30-minute clinician review**.
- **Reviewer:** _UNASSIGNED — no clinician has reviewed or approved this packet._
- **Rule set under review:** `config/rules.yaml` version `0.1-demo`, `status: draft`, `approved_by: null`, `approved_on: null`.
- **Triage reference:** `packages/engine/src/triage.ts` (existing implementation; review wording against the clinician's judgement; do not rewrite without review).
- **Scripted cases:** `tests/field/cases.csv` — 20 fictional cases with `answers_json` pre-filled; `expected_colour` and `doctor_notes` are intentionally blank for the clinician to complete **before** anyone runs the cases through the app.
- **Scope boundary:** this packet contains no approved clinical advice, no first-aid instructions beyond the scene-safety text already in the UI strings, and no diagnosis. The app remains **DEMO / not for real emergencies** until LR-01 (named clinician approval) and the other gates are satisfied.

## 1. What we need from the clinician (30-minute session)

1. **Expected colours for the 20 scripted cases** (`tests/field/cases.csv`): fill `expected_colour` with `red`, `yellow`, or `green` for each case, and add `doctor_notes` for any case where the question tree wording or path is ambiguous. If a case should have additional or different questions, note the change rather than just the colour.
2. **Question wording and safety** (Q1–Q5 below): is each question clear, safe, and in the right order for a stressed bystander? In particular, is the Q2 "Not sure" path treated safely (our draft sends it down the Q3 breathing branch and Red)?
3. **Q4 tile wording (T01–T11)** and whether any tile is missing, duplicated, or too broad/narrow.
4. **Destination rules OQ-4 to OQ-7** and the capability requirements below.
5. **Open clinical decisions** in section 4: record a decision, or explicitly mark "defer" with a reason.

## 2. Draft question tree and tiles for review

| Step | Draft wording (English) | Answers | Draft rule effect |
|---|---|---|---|
| Q1 | How many people are hurt? | 1 / 2 / 3 or more / Not sure | 2, 3+, or Not sure => **Red** (`multiple`) |
| Q2 | Is the most hurt person awake and talking normally? | Yes / No / Not sure | Yes => ask Q4; No or Not sure => Red, ask Q3 |
| Q3 | Are they breathing normally? (asked after Q2 No/Not sure) | Yes / No / Not sure | **Red**; No or Not sure additionally shows "Tell 108 now" |
| Q4 | Tap everything you see | T01–T11 or "None of these" | Any tile => **Red** |
| Q5 | Can they stand and walk? (asked only after Q4 "None") | Yes / No / Not sure | Yes => **Green**; No or Not sure => **Yellow** |

### Q4 tiles (proposed wording — needs clinical approval)

| Tile ID | Plain wording (English) | Official criteria covered (G.O. 46) |
|---|---|---|
| T01 bleeding | Heavy bleeding | Major bleeding, severe compromise |
| T02 shock | Very pale, cold, sweaty or fainting | Shock |
| T03 breathing | Struggling to breathe | Battling for life, resuscitation need |
| T04 head | Head hit with vomiting, fits, or blood/fluid from ear, nose or mouth; or deep head wound | Head injury signs, CSF leak, penetrating head injury |
| T05 torso | Deep wound or hard blow to chest or belly | Chest penetrating wound, abdominal injury |
| T06 neck | Neck hurt and bleeding | Neck injury with bleeding |
| T07 hip_thigh | Hip, pelvis or thigh badly hurt | Pelvis and femur injury |
| T08 bones | Bone through skin, or more than one broken bone | Open or multiple major fractures |
| T09 amputation | Arm, leg, hand or foot cut off | Traumatic amputation |
| T10 movement | Cannot move or feel a body part; hand or foot cold or blue | Inability to move, neurovascular compromise |
| T11 mechanism | Thrown out of vehicle, or trapped | Ejection, extraction over 5 minutes |

## 3. Draft destination rules and capability assumptions (clinician to confirm)

| Group | Draft rule in `config/rules.yaml` | Clinical/engineering status |
|---|---|---|
| Red | Nearest Level 1 if within `red_l1_max_km` (draft **20 km**, official range 20–30); otherwise nearest Level 2/3 to stabilise, then Level 1. | Threshold OQ-4 **needs clinician decision**; `20 km` is a frozen demo default only. |
| Red, no nearer Level 2/3 | Go to Level 1. | Proposed fallback — confirm. |
| Yellow | Nearest government Level 2 or 3; if none, nearest government designated, then any designated. | Confirm preference and fallbacks. |
| Green | Nearest government designated hospital; if none, any designated. | Confirm. |
| Capabilities | Red: `emergency`, `surgery`, `ct`, `blood`; Yellow/Green: `emergency`. | Draft assumption from PRD; explicit clinical confirmation required. |
| Movement | Private-vehicle movement is not advised by the app; prototype only compares routes and shows "Call 108". | Confirm safe wording/counsel against private-vehicle transport. |
| Exceptions | Skip hospital with active exception for a required capability, and state why. | Confirm wording and whether this is safe in all cases. |

**Data caveat for clinical review:** all hospital rows are **unverified draft** (`coords_checked=0`, `phone_verified=0`), default `is_emergency` is not independently confirmed for facilities, and scheme membership (TAEI/NK48) is **not** proof of current emergency capability or availability. The clinician is asked to approve the triage/destination **logic and wording**, not the current data availability.

## 4. Unresolved clinical decisions and open questions

| # | Question / decision needed | Draft default | Clinician decision or deferral |
|---|---|---|---|
| CQ-01 | OQ-4: Red Level 1 distance threshold — 20, 25, or 30 km? | 20 km | _Pending_ |
| CQ-02 | OQ-5: stabilise-then-transfer scenarios — 30 and 120 minutes? | Both shown | _Pending_ |
| CQ-03 | OQ-6a: 2+ injured always Red, regardless of other answers? | Yes | _Pending_ |
| CQ-04 | OQ-6b: is neck pain alone (without bleeding) a Red trigger, or covered only by "neck hurt and bleeding" (T06)? | T06 as worded | _Pending_ |
| CQ-05 | OQ-7: not breathing — Red plus "Tell 108 now" text? | Yes | _Pending_ |
| CQ-06 | OQ-8: "nearest emergency hospital" = nearest with `is_emergency=1`? | Yes (draft default) | _Pending_ |
| CQ-07 | Q2 "Not sure" path: route to Q3/Red as drafted? | Yes (Red) | _Pending_ |
| CQ-08 | Q5 "Not sure" => Yellow as drafted? | Yes (Yellow) | _Pending_ |
| CQ-09 | T04 head wording and T06 neck wording — any missing critical signs? | As listed | _Pending_ |
| CQ-10 | Q4 tile combinations: any tile should NOT automatically be Red if alone? | Any tile Red | _Pending_ |
| CQ-11 | Capability assumptions for Red (emergency, surgery, ct, blood) and Yellow/Green (emergency) | Draft as above | _Pending_ |
| CQ-12 | Handover assumption in staged transfer (`handover_min: 0`) and stabilisation wording | 0 min placeholder | _Pending_ |
| CQ-13 | Age eligibility / special populations: paediatric facility routing (e.g. H006 child age eligibility) and pregnant patients are not encoded in triage rules; how should the app defer to 108/clinician? | Defer to 108 / emergency care; no rule | _Pending_ |
| CQ-14 | Should any private-vehicle movement wording be added, or should 108/112 always be the only advice? | Call 108/112 only | _Pending_ |

No row above is approved. "Pending" is intentional and must remain until a named clinician records a decision.

## 5. Clinical vs engineering assumptions (kept separate)

**Clinical assumptions requiring clinician review (do not mark approved without sign-off):**
- Triage thresholds, Q1–Q5 wording/order, "Not sure" handling, and all 11 tile definitions.
- Red / Yellow / Green definitions and capability requirements (`emergency`, `surgery`, `ct`, `blood`).
- OQ-4 distance (20/25/30 km), OQ-5 stabilise scenarios, OQ-6 multiple-injured/neck pain, OQ-7 breathing, OQ-8 nearest-emergency definition.
- Paediatric/adult eligibility and any special-population handling.
- Wording of safety messages and first-aid/first-responder advice (LR-06: no first-aid instruction unless clinician-approved).

**Engineering/data assumptions already implemented for the demo (not clinical approvals):**
- `corridor-x` geometry is an OSRM-calibrated draft mainline geometry in UTM 44N, **not an official NHAI alignment or exact chainage**; demand points use linear official-chainage mapping.
- Local OSRM car routes and a **30-minute reachability analysis proxy** are modelling evidence only (`data/raw/derived/m1_osrm_reachability_phase2.json`); OSRM durations are not field travel times and the 30-minute cut-off is not an approved rule.
- Day/night multipliers in `config/speeds.yaml` remain `1.0` placeholders (labelled assumptions) because no field road-leg observations exist yet (`tests/field/legs.csv` not created; M1-10 pending).
- No official black-spot dataset exists; `black_spot` is NULL for all demand points and no black-spot claim is made.
- Hospital/destination data remain draft: `coords_checked=0`, `phone_verified=0`, blank phones, and scheme membership/designation is not current capability evidence.
- `is_emergency=1` is a Phase 1 draft value on H001–H015 only; for NK48-only facilities `is_emergency=0` means **not asserted**, not proof of absence.
- Demo mode and the "not for real emergencies" banner remain mandatory until approvals are recorded.

## 6. Sign-off record (to be completed by the reviewer — currently blank)

- Reviewer name and role: ______________________________
- Date and duration of review: ______________________________
- Cases reviewed (`tests/field/cases.csv` expected_colour filled): Yes / No
- Question wording and tile wording decision: Approved / Approved with changes / Not approved
- Destination rules and capabilities decision: Approved / Approved with changes / Not approved
- OQ-4, OQ-5, OQ-6, OQ-7, OQ-8 decisions recorded above: Yes / No
- First-aid / safety wording decision (LR-06): Approved / Not approved / No first-aid content
- Conditions or required changes before approval:
  ____________________________________________________________________
- Signature / written confirmation reference: ______________________________

**Until this sign-off is completed: `config/rules.yaml` stays `status: draft`; clinical text stays draft; the app stays in demo mode.**
