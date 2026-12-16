# Golden Hour: Product Requirements Document (PRD)

Version 1.1 · 16 December 2026 · Status: **frozen for prototype build (Day 0 sign-off)**
Companion files: `02_ARCHITECTURE.md`, `03_FOLDER_STRUCTURE.md`, `04_DB_SCHEMA.md`, `05_API_CONTRACT.md`, `06_TEAM_SPLIT.md`
Requirement IDs (FR-xx, NFR-xx, LR-xx, OQ-x) are the same as in the earlier `REQUIREMENTS.md`, so nothing needs re-mapping.

---

## 1. Summary

Golden Hour is one system with two faces:

1. **Helper app (public, offline-first):** a passer-by at a road crash taps once, shares location, answers at most 5 simple "what do you see" questions and gets a suggested hospital, with 108 and 112 one tap away on every screen.
2. **Gap Map (planning dashboard):** for every kilometre of one Tamil Nadu highway corridor, shows the *extra* travel time between the nearest emergency hospital and the nearest hospital designated for the needed level of care.

It **supports** 108 and official protocol. It does not replace them, dispatch ambulances, or diagnose.

## 2. What changed from the original pitch

The first pitch ("One-Tap Accident Reporting & Intelligent Emergency Rescue Coordination") included ambulance dispatch and live hospital coordination. Tamil Nadu already runs 108 with mapped trauma centres, so a second dispatcher would duplicate it and could not be integrated in the time available. The refined idea keeps the one-tap, bystander-first spirit and puts the new value where the existing system has a gap.

| Original pitch feature | Decision | Where it went |
|---|---|---|
| One-tap alert with GPS | **Kept** | Helper app FR-01, FR-04 |
| Ambulance dispatch, accept/reject, live tracking | **Dropped** (108 exists) | Future scope P9: 108 integration |
| Hospital suggestion by patient need | **Kept**, rule-based and doctor-approved | Destination rules (section 11) |
| Advance hospital notification | **Kept as a mock** | FR-24 mock pre-arrival alert |
| Visual first-aid for bystanders | **Kept as a gated stretch** | FR-20 / section 13; shown only after clinician approval, or as labelled demo content |
| Dashboard of active cases | **Reshaped** into Gap Map + anonymous case log | FR-32, FR-25 |
| Offline emergency help | **Promoted to core** | FR-18, NFR-04 |
| Real-time hospital availability | **Dropped** | Exception layer reports interruptions only |

## 3. Problem

After a road crash the nearest hospital may not be the one equipped for the injuries (no imaging, blood services, surgery or specialists). A transfer then adds time. Bystanders often have no idea which hospital to head for, especially if they are considering private-vehicle transport under 108/112 guidance, and district planners cannot see *where* on a corridor the network leaves long gaps.

## 4. Goals, non-goals, success measures

**Goals**
- G1. A bystander gets a safe, explainable destination suggestion in under 30 seconds, without a network after first load.
- G2. A district committee can name the three worst stretches of a corridor and the best single improvement.
- G3. Every suggestion is traceable to a rule version, a data version and a map version.

**Non-goals (version 1)**
Dispatching ambulances, diagnosis, real 108 or hospital integration, real SMS, live bed availability, live traffic, statewide coverage, native store releases, claims of lives saved.

**Success measures** (from acceptance criteria, section 17)
Median open-to-suggestion time < 30 s; decision < 100 ms; 0 of 20 scripted cases rated lower in urgency than the doctor's; gap map reports affected km, median gap and worst gap.

## 5. Scope: prototype vs actual product

| | Prototype (this submission, a few days) | Actual product |
|---|---|---|
| Form | Responsive web PWA (helper) + web dashboard | Offline-capable app (PWA first, then React Native) |
| Decision engine | Pure TypeScript package, runs in the browser | Same package, reused in React Native |
| Data | One corridor, hand-curated hospitals, synthetic or lightly verified data, `demo: true` | Official TAEI/NK-48 list, clinician-approved rules |
| Offline | Service worker caches shell + pack. Works in flight mode after first load | Same, plus printed cards and installed app |
| Server | Optional. Helper also works from a bundled pack file | Optional during an incident (D6) |
| Alerts | Mock only, labelled "not sent" | Real, after approvals |
| Banner | Permanent "DEMO: not for real emergencies" (FR-22) | Removed only after LR-01 approval |

**Design rule that makes this cheap:** nothing in the helper's decision path depends on a server. The prototype *is* the offline architecture, just served over the web.

## 6. Users

| User | Situation | Main need |
|---|---|---|
| Passer-by (primary) | Stressed, roadside, poor network, maybe one free hand | Fast, simple, Tamil or English |
| Call-taker (authorised) | Helping a caller | Lookup by kilometre marker |
| Ambulance team, toll plaza | Before and during incidents | Printed destination cards |
| District committee | Planning | Gaps, worst stretches, what-if |
| Clinical reviewer | Approves rules | Readable rules, version history |
| Data admin | Maintains records | Easy updates with source and date |

## 7. Guiding principles (apply to every requirement)

| ID | Principle |
|---|---|
| P1 | Never delay the emergency call. 108 and 112 are one tap away on every screen. |
| P2 | Decisions come from fixed, versioned, doctor-approved rules. No generative AI in the decision path. |
| P3 | The helper reports what they **see**. They never diagnose. |
| P4 | "Not sure" is treated as the more serious answer. |
| P5 | "Designated" never means "available right now". |
| P6 | The decision works without a network once the app has loaded. |
| P7 | No login and no personal details for helpers. |
| P8 | Instructions from 108 and official rules override the app. |

## 8. User journeys

**J1 Passer-by.** Open link/QR/icon → tap **Share location & start** → GPS runs while Q1–Q5 are answered → result (colour, hospital, time, reason, verification status) → Call 108 / Navigate / Call hospital / Handover card.
**J2 Committee member.** Open dashboard → pick category and day/night → see coloured stretches, worst three, median/worst gap, km affected → run what-if → export destination cards.
**J3 Admin.** Log in → record a hospital exception with expiry → exceptions file republishes → phone's suggestion changes with a reason shown.
**J4 Clinical reviewer.** Reads rules → approves rule version → production packs become publishable.

## 9. Functional requirements

Tier **A** = must be in the prototype submission. **B** = do if time allows. **C** = after the prototype.
Owner module codes are defined in `06_TEAM_SPLIT.md` (DATA, ENG, GAP, API, ADMIN, HELPER, DASH, INFRA).

### 9.1 Helper app

| ID | Requirement | Tier | Owner |
|---|---|---|---|
| FR-01 | Home screen has one dominant button that requests location **and** starts the questions. | A | HELPER |
| FR-02 | "Call 108" and "Call 112" visible on every screen (`tel:` links). | A | HELPER |
| FR-03 | Short scene-safety text: stay safe, hazard lights, do not move the injured unless in immediate danger or told to by 108; call for fire or rescue if needed. | A | HELPER |
| FR-04 | Get GPS while questions run. Show highway, kilometre, direction and coordinates in large text to read to 108. | A | HELPER |
| FR-05 | If GPS is denied, slow or inaccurate, allow kilometre-marker entry. | A | HELPER |
| FR-06 | Outside the covered corridor, say so, keep 108/112, use online fallback if available. Never guess. | A | HELPER |
| FR-07 | At most 5 question screens, one question per screen, large buttons, icons, back button. | A | HELPER |
| FR-08 | "Not sure" is treated as the serious answer. | A | ENG |
| FR-09 | Stop asking once the result is certainly Red. | A | ENG |
| FR-10 | Assign urgency group (Red, Yellow, Green) from the approved rules. | A | ENG |
| FR-11 | Suggest a hospital using the destination rules (section 11). | A | ENG |
| FR-12 | Show name, trauma level, government/private, time, distance, reason, verification status, data date. | A | HELPER |
| FR-13 | Show up to two alternatives. | A | ENG + HELPER |
| FR-14 | When the rule says stabilise first, show both steps: first hospital, then Level 1. | A | ENG + HELPER |
| FR-15 | Navigate (hand off to phone map app) and call hospital (only when a verified number exists). | A | HELPER |
| FR-16 | Handover card: observed signs, number injured, time, location, suggested hospital. | A | HELPER |
| FR-17 | Optional notes (child, pregnant). Do **not** change routing until a doctor approves a rule. | B | HELPER |
| FR-18 | Questions, decision and result work offline. | A | HELPER + ENG |
| FR-19 | Tamil and English, switchable at any point without losing answers. | A | HELPER + DATA(i18n) |
| FR-20 | Short, legally reviewed note on Good Samaritan protection and cashless schemes. | B | HELPER |
| FR-21 | "108 told me another hospital" option: the app defers to 108. | B | HELPER |
| FR-22 | Permanent "DEMO: not for real emergencies" banner until rules are approved. | A | HELPER |

### 9.2 Call-taker, alerts, logs

| ID | Requirement | Tier | Owner |
|---|---|---|---|
| FR-23 | Call-taker mode: enter corridor, direction and km; same rules and result. | B | HELPER |
| FR-24 | Mock pre-arrival alert, clearly labelled as not sent to any hospital. | A | API + HELPER |
| FR-25 | Time-stamped, anonymous case log of each step. | A | API + HELPER |

### 9.3 Planning and dashboard

| ID | Requirement | Tier | Owner |
|---|---|---|---|
| FR-26 | Split corridor into 1 km demand points, both travel directions. | A | DATA |
| FR-27 | Match crash black spots. Without official data, make no black-spot claims. | B | DATA |
| FR-28 | Travel times with local OSRM, labelled day and night assumptions. | A | GAP |
| FR-29 | Access gap per point and care category. | A | GAP |
| FR-30 | Compare direct travel with stabilise-then-transfer, showing every assumed time. | B | GAP |
| FR-31 | What-if: change a hospital's level or restore a capability, show km and minutes improved. | B | GAP + API + DASH |
| FR-32 | Map dashboard: coloured stretches, category and day/night filters, worst stretches, median and worst gap, km affected. | A | DASH |
| FR-33 | Export destination cards: CSV (A), PDF (B). | A/B | API |
| FR-34 | Export analysis results as GeoJSON. | B | GAP + API |

### 9.4 Data and administration

| ID | Requirement | Tier | Owner |
|---|---|---|---|
| FR-35 | Import hospitals and designations, each with source and date. | A | DATA |
| FR-36 | Record temporary service exceptions with start, expiry, source. | A | API + ADMIN |
| FR-37 | Record accept/decline outcomes with reasons; repeated capability declines lower confidence. | C | API |
| FR-38 | Flag stale or unverified data. | A | DATA + HELPER |
| FR-39 | Version the rules and record who approved them and when. | A | ENG + API |
| FR-40 | Import 108 monthly district transfer reports as an indirect indicator. | C | API |
| FR-41 | Publish versioned data packs, with rollback. | A | GAP (build) + API (publish) |

## 10. Question set

| # | Question | Answers | Effect |
|---|---|---|---|
| Q1 | How many people are hurt? | 1 / 2 / 3 or more / Not sure | 2+ or not sure = Red |
| Q2 | Is the worst-hurt person awake and talking normally? | Yes / No / Not sure | No or not sure = Red, ask Q3 |
| Q3 | Are they breathing normally? (only after Q2 No) | Yes / No / Not sure | Red. No or not sure shows "Tell 108 now" |
| Q4 | Tap everything you see (only if not yet Red) | 11 tiles, or "None of these" | Any tile = Red |
| Q5 | Can they stand and walk? (only if "None") | Yes / No / Not sure | Yes = Green; otherwise Yellow |

Longest path is 4 screens (Q1, Q2, Q4, Q5); the Q3 path is 3.

### Q4 tiles (wording is a **proposal**, needs clinical approval)

| Tile ID | Plain wording | Official criteria covered (G.O. 46) |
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

Multiple injured is covered by Q1; multiple injuries by tiles T01, T05, T08.

## 11. Destination rules

| Group | Rule | Basis |
|---|---|---|
| Red | Nearest Level 1 if within the configured distance (official range 20–30 km; demo uses **20**). Otherwise nearest Level 2/3 to stabilise, then Level 1. | G.O. 46, Guideline 13 |
| Red, no nearer Level 2/3 | Go to Level 1. | Proposed fallback |
| Yellow | Nearest government Level 2 or 3. If none, nearest government designated, then any designated. | Guideline 15; fallbacks proposed |
| Green | Nearest government designated hospital. If none, any designated. | Guidelines 17, 19 (adapted) |
| All | Skip a hospital with an active exception for a capability the group needs, and say why. | Exception layer |
| No candidate | Show "Call 108" screen. Never an empty or guessed result. | Safety |

Required capabilities per group (clinician to confirm): Red = emergency, surgery, ct, blood; Yellow and Green = emergency.
The threshold, fallbacks and the use of these rules for private-vehicle movement all need clinical approval (OQ-4 to OQ-7).

The normative algorithms are in `02_ARCHITECTURE.md` section 9.

## 12. Gap metric

```
emergency = nearest hospital with is_emergency = 1          (OQ-8 default)
suitable  = Red: nearest Level 1 meeting required capabilities
            Yellow/Green: preferred group from the destination rules
gap_min   = (t(suitable) - t(emergency)) / 60               (always >= 0)
direct    = t(point -> L1)
staged    = t(point -> stab) + stabilise + handover + t(stab -> L1)
```
Stabilise is run as two labelled scenarios (30 and 120 minutes) until OQ-5 is answered. Report median gap, worst gap and kilometres above 10, 20 and 30 minutes.

## 13. First-aid content (stretch, gated)

The original pitch promised visual first-aid. Under LR-06 no first-aid instruction may appear unless clinician-approved. Prototype approach: ship the **scene-safety text only** (FR-03) as Tier A. Visual first-aid cards (heavy bleeding, unconscious, suspected fracture) are Tier B, stored as i18n entries with `status: "draft"` and rendered only when the pack is `demo: true`, under a "Draft, not clinically approved" label.

## 14. Non-functional requirements

| ID | Area | Target |
|---|---|---|
| NFR-01 | Speed to answer | Median under 30 s from open to suggestion in user tests |
| NFR-02 | Decision time | Under 100 ms on a low-cost Android phone |
| NFR-03 | Download size | App under 200 KB and corridor pack under 500 KB, compressed (prototype: measure and report; fonts excluded, subset Tamil font separately) |
| NFR-04 | Offline | Full helper flow after one successful load |
| NFR-05 | Weak network | Usable first load on slow 3G within 8 s |
| NFR-06 | Accessibility | WCAG 2.1 AA, touch targets 48 px or more, colour never the only signal |
| NFR-07 | Devices | Android Chrome and iOS Safari, recent versions; 320 px width |
| NFR-08 | Privacy | No names, phone numbers or photos. Raw GPS stays on the device in normal corridor use. DPDP Act review |
| NFR-09 | Security | HTTPS, authenticated admin, rate limits, pack integrity check |
| NFR-10 | Reliability | Server failure must not stop the helper flow |
| NFR-11 | Traceability | Every result traces to rule, data and map versions |
| NFR-12 | Maintainability | Thresholds, levels and capabilities change via config, no code change. (The triage question tree is code and changes via a reviewed release.) |
| NFR-13 | Testing | Python and TypeScript engines pass the same JSON test vectors |

## 15. UX guidelines (for HELPER and DASH)

- Design for a stressed person with one hand: one question per screen, answer buttons at least 48 px tall and full width, thumb-reachable at the bottom of the screen.
- Use plain words. Avoid medical jargon. Icons support, never replace, labels.
- Colour is never the only signal: Red/Yellow/Green always come with a text label and an icon shape.
- The 108/112 bar is fixed, high contrast, and never hidden by keyboards or banners.
- Result screen order: 108 button, urgency, hospital, time, reason, verification warning, then actions.
- Use a real design system of tokens (spacing scale, 2 type sizes for body, 1 for headings, one accent colour). No decorative gradients, stock illustration, or empty hero sections. Dashboard: real map as the hero, a compact filter bar, numbers in tabular figures.
- Always show "Designated, not currently verified" and the data date. Never show a confident tone the data does not support.
- Tamil text needs a subset Noto Sans Tamil (or system font) and 10–20 percent more width. Test every screen in Tamil at 320 px.

## 16. Legal, clinical and safety gates

LR-01 A named clinician approves questions, wording, rules and first-aid text before any real use. LR-02 Legal review of medical-device status. LR-03 Legal review of disclaimers and data handling. LR-04 Check Good Samaritan wording against Section 134A of the Motor Vehicles Act. LR-05 Check how PM RAHAT and NK-48 apply together before stating any entitlement. LR-06 No first-aid instruction unless clinician-approved.
**Until LR-01 is done the app stays in demo mode.** The build refuses to publish a non-demo pack unless the rule set is `approved`.

## 17. Acceptance criteria and demo script

1. On a phone in flight mode (after first load), a tester gets a correct suggestion from a simulated GPS point.
2. All 11 tiles, all Q1–Q5 paths and all destination branches have automated tests (shared vectors, section 9 of the architecture).
3. 20 scripted cases compared with a doctor's expectation; none rated lower in urgency than the doctor's.
4. Estimated vs observed times recorded for 8–10 road legs (prototype: as many as time allows, reported honestly).
5. Every result shows verification status and data date.
6. Dashboard reports affected km, median gap and worst gap.
7. No personal data in storage or logs.

**Demo script (3 minutes)**
1. Dashboard: show the gap map and the worst stretch.
2. Phone in flight mode: tap Start at that point (simulated GPS).
3. Answer: 1 hurt, awake, tile "Hip or thigh badly hurt".
4. Show Red suggestion, staged plan and the reason.
5. Admin: mark the suggested hospital's CT unavailable. Phone (back online briefly) shows the suggestion change with the reason.
6. Run one what-if improvement on the dashboard.

## 18. Risks

| Risk | Effect | Response |
|---|---|---|
| Official hospital list not available | No real data | Hand-curate one corridor with sources; keep `demo: true` |
| No clinical reviewer | No real use | Stay in demo mode |
| Stale hospital data | Wrong destination | Dates shown, expiry, named data owner |
| Helper answers wrongly | Wrong urgency | "Not sure" = serious, lay testing, 108 overrides |
| App delays the 108 call | Harm | Call buttons first on every screen; measure in tests |
| Unsafe movement of injured person | Harm | Default advice is wait for 108 |
| OSRM times too optimistic | Wrong ranking | Road tests, labelled multipliers |
| Scope growth | Nothing finishes | Ship Tier A first; see `06_TEAM_SPLIT.md` cut list |

## 19. Frozen decisions and open questions

These defaults are **frozen on Day 0** so the four members can work in parallel. Change one only through the contract-change process in `06_TEAM_SPLIT.md`.

| # | Decision | Default for prototype |
|---|---|---|
| FD-1 | Corridor | **Team picks on Day 0**: a 50–100 km national-highway stretch with at least 2 Level 1 and 3 Level 2/3 centres within reach. Placeholder ID `corridor-x`. |
| FD-2 | Red Level 1 distance (OQ-4) | 20 km |
| FD-3 | Stabilise scenarios (OQ-5) | 30 and 120 minutes, both shown |
| FD-4 | 2+ injured always Red (OQ-6) | Yes |
| FD-5 | Not breathing (OQ-7) | Follow Red rule, plus "Tell 108 now" text |
| FD-6 | "Nearest emergency hospital" (OQ-8) | Nearest hospital with `is_emergency = 1` |
| FD-7 | Languages | English and Tamil |
| FD-8 | Direction codes | `F` = increasing km, `R` = decreasing km |
| FD-9 | Demand point ID | `P{km*10, 4 digits}{F\|R}`, e.g. km 42.0 forward = `P0420F` |
| FD-10 | Categories and periods | category in `red`, `yellow`, `green`; period in `day`, `night` |
| FD-11 | Capability names | `emergency`, `surgery`, `ct`, `blood` |
| FD-12 | Admin auth | Bearer token; roles `admin`, `reviewer`. Dashboard read endpoints public in prototype via `GAPS_PUBLIC=true` |
| FD-13 | Timestamps | ISO 8601 UTC strings everywhere |
| FD-14 | Speed multipliers | `day = 1.0`, `night = 1.0` placeholders, labelled as assumptions |

Still open and **not blocking** the prototype: OQ-2 official list access, OQ-3 reviewer, OQ-9 NK-48 renewal after 10 January 2027, OQ-10 alignment with the 112/PM RAHAT list.
