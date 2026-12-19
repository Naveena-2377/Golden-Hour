# M1 Data Quality Report (DRAFT — 2026-12-19)

**Status:** draft research/demo dataset; **no hospital is verified** (`coords_checked=0`, `phone_verified=0` for all 120 rows). No auto-verification, no clinical approval, no black-spot claim, no exact official chainage claim. Derived evidence and machine-readable hashes are in `data/raw/manifest.json` (13 sources = 12 raw documents/snapshots + 1 curated draft source).

## 1. Source provenance completeness

| Item | Count / result |
|---|---|
| Raw documents/snapshots in manifest | 12 (8 Phase 1 PDFs + 3 new official PDFs + 1 NK48 directory API JSON snapshot) |
| Curated draft source rows | 1 (`curated_draft`, source_id 9; row-level `source_date` distinguishes evidence dates) |
| Raw bytes verified vs manifest SHA-256 | 12/12 documents present and hash-matched; 3 new PDFs and NK48 JSON copied unchanged |
| Retrieval dates | Phase 1 docs `2026-12-18`; Phase 2 docs/snapshot (`go46_2022`, `fsr_nh4_2011`, `eoi_ro_chennai_2018`, `nk48_directory_api`) `2026-12-19` |
| New official PDFs | `hfw_e_46_2022.pdf` (G.O.(Ms) No.46 dated 03.02.2022, 13 pp.), `Feasibility_Report_1.pdf` (FSR Feb 2011, 242 pp.), `2_EOI-HWNMini_Toilet_ROChennai__1_.pdf` (EOI 11.05.2018, 23 pp.) — all with source URL, pages, dates and hash |
| NK48 raw snapshot | 773 rows, count field = 773, all rows `created_on/updated_on` = 2026-06-25 12:31:23; retrieved 2026-12-19 |
| Date semantics | `source_date` = retrieval date of primary evidence for the row (not publication, effective, or verification date); `document_date`, `effective_on`, `retrieved_on` tracked separately; verification date blank/pending |

## 2. NK48 directory processing and anomalies

| Stage | Count | Notes |
|---|---:|---|
| Raw NK48 rows preserved | 773 | `data/raw/derived/nk48_hospitals_clean.csv` (all rows) |
| Valid coordinates | 744 | Bounds/format check; 29 invalid rows excluded and audited |
| Invalid coordinates | 29 | 8 blank, 4 non-decimal/format (e.g. degree marks), 17 outside Tamil Nadu bounds (includes swapped/foreign coordinates) |
| Target-district valid rows | 138 | Districts: Chennai, Chengalpattu, Kancheepuram, Tiruvallur, Ranipet, Vellore, Tiruvannamalai, Tirupattur |
| Held-out target-district valid rows | 18 | 14 far (>45 km from district valid median), 4 low precision (<3 decimals both axes), 3 shared identical coordinate (overlaps: 2 low-precision/far, 1 shared/far; unique rows = 18) |
| Active NK48 candidate rows | **120** | Valid + target district + precision >=3 dp on both axes + not shared identical coordinate + within 45 km of district median: Chennai 25, Tiruvallur 25, Chengalpattu 19, Kancheepuram 14, Vellore 12, Tiruvannamalai 9, Tirupattur 8, Ranipet 8 |
| Linked to existing Phase 1 TAEI entities | 15 | Directory rows linked as separate NK48 designations to H001–H015 (no duplicate hospital rows) |
| New NK48-only candidate entities | 105 | IDs H016–H120; `is_emergency=0` = **not asserted**, not proof of absence |
| Rows with any anomaly flag | 169 | Includes 29 invalid coords, 25 shared-coordinate rows (incl. non-target rows), 15 low-precision raw rows, 88 district normalisation flags (whitespace/case/aliases), duplicate entity code `H_21147` rows 453/454, 13 nearby active facilities <=500 m, 14 far-from-median raw rows |
| Target-district rows with excluded anomaly detail | 18 | Listed individually in `nk48_selection_summary.json` / verification HTML |

**Curation rules (documented in `scripts/curate_nk48.py`):** district strings are trimmed and case/alias-normalised; `Govt/GOVT` -> `gov`, `Pvt/PVT` -> `private`; `Level 1/2/3` -> 1/2/3. Raw anomalies are preserved, not deleted. No capability, emergency-service, phone or availability inference is made from NK48 membership.

## 3. Curated hospital and designation completeness

| Field / group | Coverage | Status / limitation |
|---|---|---|
| Hospital rows | 120 (H001–H120) | 43 `gov`, 77 `private`; 15 Phase 1 TAEI entities + 105 new NK48-only |
| `coords_checked=1` | 0 / 120 (0%) | All `coords_checked=0`; human map check pending |
| `phone_verified=1` | 0 / 120 (0%) | All `phone_verified=0`; `phone` blank for all 120 |
| `name_ta` | 0 / 120 (0%) | Blank pending Tamil naming/translation |
| `address` | 15 / 120 (12.5%) | Phase 1 rows only; NK48 directory provides no street address |
| `source_date` | 15 @ 2026-12-18; 105 @ 2026-12-19 | Retrieval dates, not verification/publication dates |
| `is_emergency` | 15 = 1 (Phase 1 draft default); 105 = 0 (not asserted) | Not independently verified; 0 is not evidence of absence |
| Designations | 135 | 15 TAEI + 120 NK48; schemes kept separate, never merged/equated |
| Designation levels | TAEI: L1 5, L2 4, L3 6; NK48: L1 34, L2 39, L3 47 | Level comes from source/directory as labelled |
| `order_ref` blank | 0 / 135 | All populated with source/order reference |
| `effective_on` blank | 126 / 135 (120 NK48 + 6 TAEI) | Left blank where extracted source does not state an effective date; 9 TAEI populated from Phase 1 order context |

**Resolved/flagged identity and conflict items:**
- **H004 Omandurar:** Phase 1 TAEI Level 2 entity linked to NK48 row 220 Level 1 (Govt Omandhurar Medical College & Hospital); separate NK48 row 224 (Govt Super Speciality Hospital, Omandur) created as H040, ~315 m from H004, flagged nearby possible campus overlap, not merged; campus/block/identity unresolved.
- **H005 Royapettah:** NK48 row 221 coordinate is ~3.2 km from Phase 1 OSM candidate; both retained as separate evidence on the same entity (Phase 1 candidate not silently swapped); TAEI Level 2 vs NK48 Level 1 kept separate.
- **H006 ICH Egmore:** paediatric facility flagged for clinical age-eligibility escalation (not an M1 rule); nearby NK48 row 226 (IOG Egmore) is H041, ~176 m, not merged.
- **H009:** NK48 row 244 ~1.9 km from Phase 1 OSM candidate — conflict flagged.
- **H012:** NK48 row 572 ~758 m from Phase 1 OSM candidate (directory point near UPHC/Nithin's Clinic) — conflict and endpoint-snapping concern flagged.
- **H015:** NK48 row 169 ~6.9 km from Phase 1 OSM candidate — conflict flagged.
- **Matched rows:** H001 (~110 m, Madras Medical College), H002 (~83 m), H003 (~175 m), H007 (~60 m), H008 (~214 m), H010 (~149 m), H011 (~73 m), H013 (~152 m), H014 (~412 m, district/name check) flagged where relevant.

## 4. Corridor geometry calibration and reachability error

| Metric | Phase 1 provisional (stored haversine) | Phase 1 recomputed UTM 44N | Phase 2 calibrated draft (UTM 44N) |
|---|---:|---:|---:|
| Geometry points | 1,401 | 1,401 | 1,325 |
| Geometry length | 97,112.8 m | 97,119.9 m | **93,187.8 m** |
| Difference vs official RFP span 93,291 m | +3,821.8 m (+4.1%) | +3,828.9 m | **-103.2 m (-0.11%)** |
| Mean UTM spacing per official km | — | 1,041.0 m | **998.9 m** |
| PIM anchor residual (also uniform distortion) | +776.5 m (stored linear-map discrepancy -713.9 m) | +776.5 m (recomputed linear-map error -742.1 m) | **+1.8 m** (linear-map error -42.7 m) |
| Nemili toll anchor residual | +702.8 m | +702.8 m | **-71.9 m** |
| Walajapet toll residual (FSR 104.900 basis) | +720.1 m | +720.1 m | **-54.6 m** |
| FSR NH-46 junction residual (FSR 106.800 basis) | +560.9 m | +560.9 m | **-213.8 m** |
| Endpoint residual vs RFP end | +3,828.9 m | +3,828.9 m | **-103.2 m** |

- **Root cause:** the Phase 1 route included ~3.9 km of start approach roads (EVR Periyar Salai/Chennai Bengaluru Highway) and ~4.0 km of end off-ramp/NH-40/local connectors; the calibrated OSRM route runs NH-48 mainline endpoints instead. The unsourced ~70 m synthetic start stub was explored and **rejected** (not supported by official/official map evidence; no piecewise fitting applied).
- **No exact official chainage claim:** anchor residuals up to -213.8 m remain because independent OSM/FSR/EOI/RFP chainage bases differ; linear official-chainage mapping is retained on the draft geometry. Official NHAI alignment/chainage geometry is unavailable.
- **Demand points:** 188 points (94 km values 14–107 × F/R), geometry id `corridor-x` retained; every `black_spot` is NULL because no official MoRTH/NHAI black-spot dataset exists (optional snapping disabled with no data).
- **Travel-time / reachability model:** 360/360 local OSRM car routes succeeded for 120 hospitals × 3 nearest integer-km corridor points (0 failures); median minimum 20.8 min, minimum 1.7 min, maximum 113.0 min; 83/120 within a 30-minute **analysis proxy** (24 <=10 min, 57 <=20 min, 98 <=45 min, 107 <=60 min). This is a modelling snapshot (OSM 2026-12-16 snapshot), **not field travel time**; the 30-minute cut-off is not an approved rule.
- **Travel-time multipliers and black spots:** day/night multipliers remain `1.0` labelled assumptions (`config/speeds.yaml`) until field legs (`tests/field/legs.csv` not yet collected) are documented; no black-spot claims are made.

## 5. Known limits and required human actions

1. All 120 hospital candidate coordinates/campus/entrances require independent human map checks (HTML report `docs/m1_hospital_verification.html`); only then may `coords_checked=1` be set.
2. Phones and emergency-service capability are unverified/blank; NK48/TAEI designation is not proof of current availability or capability.
3. Clinical review packet (`docs/clinical_review.md`) and 20 scripted cases (`tests/field/cases.csv`) need a named clinician; expected colours are blank pending clinician input.
4. Legal checklist LR-02..LR-05 (`docs/legal_checklist.md`) awaits legal review; open questions OQ-2, OQ-3, OQ-9, OQ-10 remain.
5. Official NHAI alignment/chainage geometry and official black-spot data remain missing; geometry stays a calibrated draft.
6. Field time observations (M1-10) and routing map cross-checks (`tests/field/routing_check.csv`, 10 `NOT_RUN`) remain pending; no status was auto-marked.
7. Tamil translations are draft and need native/Tamil layout review at 320 px (M1-12/M4); `name_ta` remains blank for all hospitals.

**Artifact index:** raw manifest `data/raw/manifest.json`; NK48 derived CSVs `data/raw/derived/nk48_*.csv`; calibration evidence `data/raw/derived/m1_corridor_calibration.json`; reachability `data/raw/derived/m1_osrm_reachability_phase2.json`; verification report `docs/m1_hospital_verification.html`; clinical packet `docs/clinical_review.md`; legal checklist `docs/legal_checklist.md`; i18n check `scripts/check_i18n.py`.
