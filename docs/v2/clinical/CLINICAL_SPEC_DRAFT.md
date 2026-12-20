# Clinical specification drafts: triage and destination rules (CQ-01 to CQ-08)

- **Status: DRAFT. Not clinically approved.** No clinician has reviewed or signed this document. Reviewer: _UNASSIGNED_.
- **Scope:** the eight open decisions CQ-01 to CQ-08 in `docs/clinical_review.md` section 4 (OQ-4 to OQ-8, and the Q2 and Q5 "Not sure" paths). This is our reading of the paste "eight outstanding clinical specification issues"; the packet itself lists 14 open items (CQ-01 to CQ-14). CQ-09 to CQ-14 are not covered here.
- **Prepared:** 2026-12-19, engineering draft to support the clinician review.
- **Runtime effect:** none. `config/rules.yaml` stays `status: draft`, the rule engine stays labelled `MOCK RULE, NOT CLINICAL`, and the app stays in demo mode. Nothing in this document changes behaviour.
- **Destination authority:** the app gives advice only. The receiving hospital and the emergency professionals on scene and at 108 retain destination authority (TN 108 model: the ambulance team and the Emergency Response Centre doctor decide). The app never authorises transport.

## 0. Project decisions applied (2026-12-19) and what changed in code

Decisions from the project owner, recorded here with the change made:

| Issue | Decision | Change made |
|---|---|---|
| Fixed distance and time thresholds | Remove unsupported thresholds from proposed clinical logic. Engineering search limits may be defined separately. | **Done.** `red_l1_max_km` removed from `config/rules.yaml`, `packages/engine/src/select.ts`, `pipeline/select.py`, `pipeline/pack.py` (validator), `contracts/vectors/reference_select.py`, the parity generator, and the pack fixtures (`contracts/fixtures/pack.sample.json`, `data/out/packs/corridor-x/2026.12.1.json`; manifests updated to the new bytes). The validator now rejects the old key. Stabilise scenario durations (30/120 min) are unchanged and remain labelled engineering what-if scenarios in `config/speeds.yaml`, not clinical rules. |
| Hospital selection | Capability-first matching and road travel estimates, in demo mode. | **Partly done.** Red now picks the nearest Level 1 by road estimate with no distance cut-off. A stabilise hospital (levels 2/3) is used first only when road estimate says it is reached sooner, and only if one exists. **Not done:** capability-first matching. The pack has no per-hospital capability data (all capability claims are unverified), so there is nothing to match on. Adding that needs a data schema decision (see section 6). |
| Injury assessment gaps | Document and prepare evidence-backed draft corrections for clinical review. | **Documented and drafted, not applied** (frontend frozen). See section 2, CQ-04, and section 7. |
| `is_emergency` flag | Treat as a facility attribute, not proof of treatment suitability. | **Done in logic:** the destination rule no longer uses `is_emergency` (the engine never read it; the pipeline gap analysis label is updated in section 6). **Frontend strings still say "designated" for it** (see section 4). |
| Clinical approval | Remains pending without blocking prototype development. | Unchanged. Nothing is marked approved. |
| Frontend | Keep frozen. | **Not changed.** Required frontend changes are listed in section 4. |

**Current Red behaviour (2026-12-19, implemented):** the plan is the nearest Level 1 hospital by road estimate. A Level 2/3 hospital reached sooner is reported as `stabilise_option` with `status: "requires_protocol"`, including its validated transfer leg to the Level 1 hospital. It is never selected automatically. Example, P0420F (day): plan H001 (1320 s); option H003 (300 s), transfer to H001 (1400 s). This is the rule that a clinician must decide (CQ-02).

**Reason codes:** `L1_NEAREST` (Level 1 plan), `NO_L1_FOUND` (fallback when no Level 1 candidate exists), `PREFERRED` (Yellow and Green), `NONE`. `L1_WITHIN_RANGE`, `STABILISE_FIRST` and `L1_NO_NEARER_OPTION` are retired.

## 1. Sources

Accessed 2026-12-19 from this environment. Locally saved copies were checked by text extraction.

| ID | Source | Access | What it covers for this decision |
|---|---|---|---|
| S1 | MoHFW, *Standard Treatment Guidelines: Major Trauma* (STG-MajorTraumaMainDocument v5.0, 2017), https://clinicalestablishments.mohfw.gov.in/sites/default/files/standard-treatment-guidelines/9451.pdf | Read (84 pp.) | Clinical management and in-hospital trauma team. **Explicitly excludes** "whom to transfer, where to transfer" from scope (section D(e), "Clinical issues that will not be covered"). Pre-alert content (section 9.4.3). Golden-hour statements in the closing recommendations on public training and ambulance equipment. |
| S2 | Tamil Nadu Government, G.O. (Ms) No. 46, Health and Family Welfare, 03.02.2022, Nammai Kakkum 48 operational guidelines, https://kygcms.tn.gov.in/cms_migrated/document/GO/hfw_e_46_2022.pdf | **Not read.** Host unreachable (connection timed out) at 2026-12-19. A search snippet says triage uses pulse, BP, respiratory rate, consciousness, ability to walk, and deformities, and begins a critical-criteria list with penetrating wounds. Snippet only, unverified. | The packet cites it as the source for the "official range 20–30 km". **Not confirmed.** |
| S3 | Tamil Nadu 108 ambulance service study (IIT Madras, CTAP), *108 Final Report*, https://hss.iitm.ac.in/ctap/wp-content/uploads/2023/01/108-Final-Report.pdf (251 pp.) | Read | Dispatch practice: the nearest ambulance is assigned; the patient goes to the **nearest hospital with the required facilities** (section 4.9, Emergency Care Centre). The EMT gives a Pre-Arrival Intimation (PAI) to the receiving hospital, and doctor advice is taken in transit if the case is critical. About 280 government hospitals are assigned to 108. The Emergency Care Centre supports the Golden Hour (section 4.9). |
| S4 | US CDC, *Guidelines for Field Triage of Injured Patients* (MMWR RR-6101, 2011), https://www.cdc.gov/mmwr/preview/mmwrhtml/rr6101a1.htm | Read. CDC states these guidelines are no longer updated and that the American College of Surgeons guideline supersedes them. | Physiologic criteria (GCS ≤13; SBP <90; RR <10 or >29 or ventilatory support) and anatomic criteria (all penetrating injuries to head, neck, torso, and proximal extremities; pelvic fracture; paralysis; amputation proximal to wrist or ankle; etc.) go to the highest level of care. Gives **no distance or time threshold** for reaching a trauma centre. |
| S5 | WHO/IATSIC, *Guidelines for Essential Trauma Care* (2004), ISBN 92 4 154640 9 | Searched only. WHO's own page was not retrieved. Third-party copies are unverified. | Describes resource levels from clinic to tertiary care. Does not provide a km or minute threshold that we could verify. |
| S6 | MoHFW trauma programme brief (Level I–III trauma care facilities) | **Not retrieved.** Host name did not resolve. A search snippet says Level III = district/tehsil hospitals with 100–200 beds; Level II definitive care for severe trauma; Level I only at medical colleges with more than 500 beds. Snippet only. | Background for trauma-centre levels. Not used for any rule below. |

**Not found in any accessible source:** a km threshold for the nearest Level 1 centre (CQ-01), a minute threshold for stabilise-then-transfer (CQ-02), a rule for multiple casualties (CQ-03), a rule for neck pain alone (CQ-04), or a rule for "is_emergency" (CQ-06).

## 2. Decisions

Each row gives the draft proposal. "Evidence" says what the source supports. Confidence is for the draft only, not a clinical decision.

### CQ-01: Red, nearest Level 1 within distance threshold (OQ-4: 20, 25 or 30 km?)

- **Current packet default:** 20 km (`red_l1_max_km`). Packet says official range 20–30.
- **Evidence:** No accessible source gives a km threshold. S2 (which the packet cites) is not reachable. S3 describes nearest hospital with required facilities, not distance. S4 gives no distance rule.
- **Draft proposal:** Do not select a distance as a clinical rule. Keep the 20 km value as a **demonstration-only default**, labelled "unsourced demo threshold". Propose replacing it with a capability-first rule: nearest hospital that has the required, verified capability, with distance used only as a tie-breaker. Drop the "official range 20–30" wording until S2 is read.
- **Status (2026-12-19 decision):** the distance value is removed from clinical logic as directed. The nearest Level 1 is chosen by road estimate. Whether any distance rule should exist is a clinician question, not an engineering default. Needs S2 read (when reachable) and a clinician decision.

### CQ-02: Stabilise-then-transfer scenarios (OQ-5: 30 and 120 minutes?)

- **Packet default:** show both 30 and 120 minutes.
- **Evidence:** No accessible source gives these thresholds. S1 says staged transfer is clinical judgment and discusses in-hospital time to CT and intervention, not inter-hospital time.
- **Draft proposal:** Keep both values as demo-only labels. Add "clinician to define" text. Do not present either as a standard.
- **Status (2026-12-19 decision):** the 30/120 minute values are not used by any clinical rule. They remain engineering what-if scenarios in the gap analysis only. Clinician decision still needed on whether staged transfer should exist at all.

### CQ-03: Two or more injured is always Red (OQ-6a)

- **Packet default:** yes, always Red.
- **Evidence:** No accessible source defines this. S4 applies to individual patients, not casualty counts. Mass-casualty triage systems are outside these sources.
- **Draft proposal:** Keep "Red" as the conservative default: over-triage costs less than under-triage in this case. Mark as an engineering safety default, not a clinical rule. Clinician to confirm or replace.
- **Status:** DRAFT default with no source. Clinician decision needed.

### CQ-04: Neck pain alone as a Red trigger (OQ-6b)

- **Packet default:** T06 as worded: "Neck hurt **and bleeding**".
- **Evidence:** S4 Step Two (highest level, anatomic): "all penetrating injuries to head, neck, torso, and extremities proximal to elbow or knee". S4 does not make neck pain alone a trigger.
- **Gap found:** T06 covers neck injury with bleeding only. S4 treats **any penetrating neck injury** as highest-level. T06 would not catch a penetrating neck wound that is not bleeding, as the wording stands. T04 and T05 already cover deep head and chest or abdominal wounds, but no tile covers penetrating wounds to the proximal limbs (above elbow or knee), which S4 also treats as highest level.
- **Draft proposal:** Keep neck pain alone **out** of Red (no source supports it). Propose adding a tile for "penetrating wound to neck" (S4), and asking the clinician to review T04, T05, and T06 against S4 Step Two.
- **Status:** GAP. Proposed frontend tile change is listed in section 4.

### CQ-05: Not breathing normally, Red plus "Tell 108 now" (OQ-7)

- **Packet default:** Red, and the text "Tell 108 now" appears when breathing is No or Not sure.
- **Evidence:** S4 Step One: respiratory rate <10 or >29, or need for ventilatory support, goes to the highest level. S1 section 1 (pre-hospital airway and breathing priority).
- **Draft proposal:** Keep Red. "Tell 108 now" is a safety instruction consistent with S3 (108 is the dispatch route). The "Not sure" case stays Red as a safety default.
- **Status:** SUPPORTED by S4 for the breathing-No case; the Not-sure case is a safety default. Clinician to confirm wording.

### CQ-06: "Nearest emergency hospital" = nearest with `is_emergency = 1` (OQ-8)

- **Packet default:** yes, `is_emergency = 1`.
- **Evidence:** S3 says the nearest hospital **with the required facilities** is the destination standard. `is_emergency` is not a capability flag. The packet already says `is_emergency = 1` is a Phase 1 draft value on H001–H015 only, and that `0` means not asserted.
- **Draft proposal:** Replace the definition with "nearest hospital that has the required capability verified against the required capability list (CQ-11)". Until capabilities are verified, the app should show "capability not verified" rather than rank by a flag.
- **Status:** PROPOSED CHANGE to definition. Needs clinician agreement and capability data that is not yet verified.

### CQ-07: Q2 "Not sure" (is the patient awake and talking normally?) routes to Q3 and Red

- **Packet default:** Not sure goes to Q3, and the result is Red.
- **Evidence:** S4 Step One: GCS ≤13 goes to the highest level. Consciousness not known cannot be treated as normal. S1 section on head injury lists impaired consciousness as an alarm sign.
- **Draft proposal:** Keep. Unknown consciousness is treated as potentially serious. This matches the project rule that unknown is never treated as absent.
- **Status:** SUPPORTED as a conservative safety default. Clinician to confirm.

### CQ-08: Q5 "Not sure" (can they stand and walk?) routes to Yellow

- **Packet default:** Yes goes to Green; No or Not sure goes to Yellow.
- **Evidence:** S2 (not read) reportedly includes "whether able to walk" as a triage input. Neither S1 nor S4 covers walking. S4 Step Four: "EMS provider judgment".
- **Draft proposal:** Keep Yellow for Not sure. It is the middle, cautious level. Clinician to confirm.
- **Status:** DRAFT default. Source partly supports the input, not the mapping.

## 3. Summary of what is and is not evidence-backed

- **Supported by an accessible source:** Red criteria for physiologic and anatomic injury (S4), the "nearest with the required facilities" dispatch practice (S3), and the pre-alert content (S1 section 9.4.3).
- **Supported only as conservative safety defaults:** CQ-03, CQ-05 (Not-sure case), CQ-07, CQ-08.
- **Unsourced demo values, to be replaced or confirmed:** CQ-01 (20 km), CQ-02 (30 and 120 minutes).
- **Gap identified:** CQ-04 (penetrating neck wound not covered by T06 wording).
- **Definition to change:** CQ-06 (`is_emergency` as the "nearest emergency" test).
- **Not covered by any source here:** which hospital to choose. S1 excludes it, and no Indian national document in the search results defines destination rules.

## 4. Frontend changes required (recorded only, not implemented)

Changes caused by this decision that the frozen frontend does not yet reflect:
- `web/helper/src/i18n/v2.ts` string `reason.L1_WITHIN_RANGE` must be renamed to `reason.L1_NEAREST` with new wording (no range check exists).
- `lib/evidence.ts`: "designated" wording for `is_emergency` should say "facility flag, not treatment suitability".
- Show `stabilise_option` as a separate, labelled option ("requires professional decision"), with its transfer time. It must not look like the plan.
- The frozen test `web/helper/test/app.flow.test.tsx` "Red at km 80 shows the staged plan" expects the old stabilise-first plan; it needs updating when the frontend is unfrozen.


Per the paste, frontend work is not resumed. These changes are recorded for later:

1. Add a Q4 tile for **penetrating wound to neck** (CQ-04), and review T04–T06 against S4 Step Two.
2. Show "capability not verified" instead of ranking by `is_emergency` (CQ-06).
3. Show the unsourced distance and stabilise values with a "demo threshold" label (CQ-01, CQ-02). The label must stay visible.
4. Keep "Tell 108 now" (CQ-05). No change to the Call 108 simulation popup.

## 5. What is needed to close these

1. Read S2 (G.O. 46) from a reachable copy, and record the exact wording of any distance, time or triage criteria it contains.
2. Obtain the MoHFW trauma programme brief (S6) and the WHO guideline (S5) from a reachable source.
3. Clinician decisions on CQ-01 to CQ-08, recorded in `docs/clinical_review.md` section 6.
4. Verified capability data for each hospital (CQ-06, CQ-11) before any ranking is shown as fact.

**No row above is approved.** Until a named clinician records a decision, every row remains draft and the app remains in demo mode.

## 6. Engineering follow-ups (not clinical approvals)

1. **Capability-first matching (not built).** Each hospital needs a per-capability record (`emergency`, `surgery`, `ct`, `blood`) with its own source and verification status. Today the pack carries only `is_emergency`, `level` and `ownership`, and the sources do not verify capabilities. Proposed schema: `capabilities: {<name>: {status: documented|unknown|conflicting, source, source_date}}`, with unknown never treated as available. Needs a schema decision and data work before ranking can use it.
2. **`is_emergency` label.** `pipeline/gap.py` docstring updated: the flag is a facility attribute used only as the gap-analysis reference point. Frontend wording still needs change (section 4).
3. **Search limits.** Any candidate search radius used to build packs is an engineering limit, defined separately from clinical rules. None has been added in this change.

## 7. Injury assessment gap corrections (drafts, not applied)

Source for each draft: S4 (CDC field triage, highest-level anatomic criteria). These are drafts for clinician review. They are **not** applied in the frontend (frozen).

| Draft ID | Current packet wording | Gap against S4 | Draft correction for review |
|---|---|---|---|
| T06 (neck) | "Neck hurt and bleeding" | Misses penetrating neck wounds that are not bleeding | Keep T06. Add **T12 penetrating neck wound** (any penetrating wound to the neck). |
| T04/T05 | Deep head wound; deep wound or hard blow to chest or belly | Penetrating wounds to head/torso covered; blunt head and torso injuries are partly covered | Clinician to confirm T04/T05 wording against S4 Step Two. |
| Limbs (new) | Not covered | S4 treats penetrating wounds to extremities proximal to elbow or knee as highest level | Add **T13 penetrating wound to arm or leg above elbow or knee**. |
| Pelvis | T07 "hip, pelvis or thigh badly hurt" | S4 lists pelvic fracture as highest level | Clinician to confirm T07 covers pelvic fracture explicitly. |
| Paralysis | T10 covers inability to move a body part | S4 lists paralysis; T10 is limb-focused | Clinician to confirm whether spinal paralysis needs its own tile. |

These draft tiles change the Q4 list, which is frontend work and is therefore frozen. They are recorded here only.

## 8. Clinician questions added

- Is "any penetrating neck wound" the correct Red trigger, given that neck pain alone is excluded?
- Should the stabilise-first comparison (road estimate, Level 2/3 before Level 1) exist at all? It replaced the distance rule.
- Is a private Level 2 hospital (H003 in the sample pack) an acceptable stabilise destination? The packet does not restrict ownership for Red.
