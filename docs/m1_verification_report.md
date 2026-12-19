# M1 Phase 2 Final Verification Report — NH-48 Maduravoyal–Walajapet (DRAFT / DEMO)

- **Prepared:** 2026-12-19 (Phase 1 sources retrieved 2026-12-18; Phase 2 PDFs/API snapshot retrieved 2026-12-19)
- **Branch / base:** `feature/member-2`, base HEAD `b88de9e`; all work remains uncommitted (no commit/push/stage performed by this task)
- **Corridor:** `corridor-x`, NH-48 Maduravoyal–Walajapet, official chainage 13.800–107.091 km (span 93.291 km; NHAI RFP pp.1–2). ID and contracts unchanged.
- **Status:** **DRAFT / DEMO / UNVERIFIED.** All 120 curated hospital candidates have `coords_checked=0` and `phone_verified=0`; all phones are blank; `config/rules.yaml` is `version: "0.1-demo"`, `status: draft`, `approved_by: null`. No clinical, legal, official-alignment, exact-chainage, availability, capability or black-spot claim is approved.
- **Phase 1 preservation:** the earlier report is archived unchanged at `docs/m1_phase1_verification_report.md` (26,892 bytes). Phase 1 raw/curated/derived inputs remain intact; changed Phase 1 outputs are explicitly superseded where noted below.

---

## 1. Corridor geometry investigation and before/after calibration

**Root cause found:** the Phase 1 provisional geometry length error was caused mainly by start/end connector roads, not by ordinary NH-48 mainline distortion. The old OSRM route started with ~3.9 km of approach roads (EVR Periyar Salai / Chennai Bengaluru Highway, SHU86) and ended with ~4.0 km of off-ramp/NH-40/local connectors and Vannivedu Road. Evidence is in `data/raw/derived/m1_corridor_calibration.json`; the old raw route JSON is preserved.

**Calibration decision:** regenerate geometry and demand points using the raw local-OSRM car route between NH-48 mainline endpoints/waypoints (`data/raw/derived/corridor_osrm_calibrated_raw.json`, local OSRM v5.26.0 MLD, OSM Geofabrik Southern Zone snapshot 2026-12-16). No piecewise anchor fitting was applied; linear official-chainage mapping is retained in `pipeline/corridor.py`. The explored ~70 m synthetic start stub at `[80.16115, 13.061286]` was **rejected** because it is unsourced (it would have reduced residuals but would fit geometry to chainage without evidence).

| Metric | Phase 1 provisional (stored haversine) | Phase 1 recomputed UTM 44N | Phase 2 calibrated raw OSRM (UTM 44N) |
|---|---:|---:|---:|
| Geometry points | 1,401 | 1,401 | **1,325** |
| Geometry length | 97,112.8 m | 97,119.9 m | **93,187.8 m** |
| Difference vs official 93,291 m span | +3,821.8 m (+4.1%) | +3,828.9 m | **−103.2 m (−0.11%)** |
| Mean UTM spacing per official km | — | 1,041.0 m | **998.9 m** |
| PIM Km 50+800 anchor: along / residual | 37,801.9 m / — (recomputed +776.5 m) | 37,776.5 m / +776.5 m | **37,001.8 m / +1.8 m** |
| Nemili/Sriperumbudur toll anchor: along / residual | — | 24,702.8 m / +702.8 m | **23,928.1 m / −71.9 m** |
| Walajapet toll (FSR Km 104.900 basis): along / residual | — | 91,820.1 m / +720.1 m | **91,045.4 m / −54.6 m** |
| FSR Walajapet NH-46 junction (FSR Km 106.800 basis): along / residual | — | 93,560.9 m / +560.9 m | **92,786.2 m / −213.8 m** |
| Endpoint vs RFP end km 107.091 residual | +3,821.8 m | +3,828.9 m | **−103.2 m** |
| PIM independent linear-map discrepancy | −713.9 m stored | −742.1 m | **−42.7 m** |

- **Endpoints/waypoints:** calibrated route snapped waypoints are start `[80.160504, 13.061303]` and end `[79.38316, 12.915398]` (recorded from OSRM waypoints). OSRM snaps waypoints to the road network; exact official endpoint markers and entrance/off-ramp geometry are not officially supplied.
- **Final geometry artifact:** `data/curated/corridor.geojson`, same feature id `corridor-x`, 1,325 coordinates, `geometry_status: osrm_calibrated_draft`, UTM 44N length 93,187.8 m, Haversine 93,181.7 m. The Phase 1 geometry is preserved at `data/raw/derived/corridor_provisional_phase1.geojson` (1,401 coordinates, 97,112.8 m stored).
- **Not claimed:** this is **not** an official NHAI alignment drawing and **not** exact official chainage. Anchor residuals up to −213.8 m remain because FSR (2011), EOI (2018) and RFP (2022–23) chainage bases differ and OSM anchor points are not survey markers. No official NHAI alignment/chainage geometry was supplied.
- **Demand points:** `python -m pipeline corridor` regenerated 188 rows = 94 integer km values (14–107) × F/R directions, linear official-chainage mapping in UTM 44N (EPSG:32644), IDs `P0140F`…`P1070R`. Every `black_spot` is `NULL`; no official MoRTH/NHAI black-spot dataset exists, so optional black-spot snapping is disabled and no claim is made.
- **H012 suspicious 2.1-second route resolved/flagged:** Phase 1's 2.1 s/50 m route was not a valid travel-time signal — the old provisional P1070F fell ~0.09 km straight-line from the H012 candidate, producing a short endpoint-snapped route. On calibrated geometry P1070F is ~3.03 km straight-line and H012's minimum proxy is **3.4 min** via P1060F (4,101.7 m, 205.0 s); P1070F itself is 6.5 min. H012's NK48 directory row 572 is still ~758 m from the Phase 1 OSM candidate (near a UPHC/clinic), so the coordinate conflict and endpoint snapping remain human map-check items.
- **Travel-time assumption boundary:** `config/speeds.yaml` day/night multipliers remain `1.0` placeholders (labelled assumptions); no field legs (`tests/field/legs.csv`) have been collected. OSRM durations are modelling, not field times, and the 30-minute cut-off is an M1 analysis proxy, not an approved rule.

## 2. Updated hospital shortlist and reachability evidence

**Curated shortlist:** **120 draft hospital entities** (`H001`–`H120`) in `data/curated/hospitals.csv`; **135 designation rows** in `data/curated/designations.csv` (TAEI and NK48 kept separate). All rows remain unverified drafts.

| Dimension | Count / detail |
|---|---:|
| Hospital candidates | 120: 15 Phase 1 TAEI-existing entities + 105 new NK48-only entities |
| Ownership | 43 `gov` (15 Phase 1 + 28 new), 77 `private` (all new NK48-only) |
| Active NK48 directory rows | 120 of 773 raw rows; 15 linked to H001–H015; 105 new H016–H120 |
| Active rows by district | Chennai 25, Tiruvallur 25, Chengalpattu 19, Kancheepuram 14, Vellore 12, Tiruvannamalai 9, Tirupattur 8, Ranipet 8 |
| TAEI levels (15 designations) | Level 1: 5, Level 2: 4, Level 3: 6 |
| NK48 levels (120 designations) | Level 1: 34, Level 2: 39, Level 3: 47 |
| Draft flags | 120/120 `coords_checked=0`, `phone_verified=0`, blank phone; `name_ta` blank; 15/120 have Phase 1 address only |
| Source dates | 15 rows `source_date=2026-12-18` (Phase 1 retrieval); 105 rows `source_date=2026-12-19` (NK48 retrieval) |

**Phase 2 local-OSRM reachability evidence:** `data/raw/derived/m1_osrm_reachability_phase2.json` covers all 120 hospitals. For each hospital the three straight-line nearest unique integer-km demand-point positions were routed point → hospital: **360/360 routes succeeded, 120/120 hospitals have a route, 0 failures**. Minimum OSRM modelled duration per hospital: minimum **1.7 min** (H070), median **20.8 min** (as recorded in the evidence summary; sorted middle pair is 20.6/20.8), maximum **113.0 min** (H019). **83/120** are within the 30-minute analysis proxy; **37/120** exceed 30 min and **13/120** exceed 60 min. Bands: ≤10 min 24; ≤20 min 57; ≤30 min 83; ≤45 min 98; ≤60 min 107. By district, within-30 counts are Chennai 25, Tiruvallur 19, Kancheepuram 13, Chengalpattu 12, Ranipet 7, Vellore 7; none in Tiruvannamalai or Tirupattur.

**Phase 1 entities (H001–H015) minimum local-OSRM proxy** (also embedded per card in the verification HTML):

| ID | Draft facility | Min proxy (min) | Nearest checked point |
|---|---|---:|---|
| H001 | Rajiv Gandhi Government General Hospital | 13.9 | P0140F |
| H002 | Government Stanley Medical College Hospital | 16.5 | P0140F |
| H003 | Government Kilpauk Medical College Hospital | 10.6 | P0140F |
| H004 | Government Omandurar Medical College Hospital | 14.2 | P0140F |
| H005 | Government Royapettah Hospital | 15.7 | P0140F |
| H006 | Institute of Child Health and Hospital for Children, Egmore | 12.3 | P0140F |
| H007 | Government Peripheral Hospital, Periyar Nagar | 15.4 | P0140F |
| H008 | Government Chengalpattu Medical College Hospital | 35.4 | P0490F |
| H009 | Government Sriperumbudur Taluk Hospital | 1.9 | P0420F |
| H010 | Government Kancheepuram District Headquarters Hospital | 6.4 | P0710F |
| H011 | Government Wallajabad Taluk Hospital | 21.2 | P0640F |
| H012 | Government Walajapet District Headquarters Hospital | 3.4 | P1060F |
| H013 | Government Vellore Medical College Hospital | 35.2 | P1070F |
| H014 | Government Ambur Taluk Hospital | 75.6 | P1070F |
| H015 | Government Gudiyatham Taluk Hospital | 52.7 | P1060F |

- **11/15** Phase 1 TAEI entities are within the 30-minute proxy; H008 and H013 are Level 1 but exceed it (35.4 / 35.2 min), and H014/H015 are farther south (75.6 / 52.7 min). Of NK48 designations, 26/34 Level 1, 35/39 Level 2 and 22/47 Level 3 are within 30 min.
- **Caveat:** all times are modelled OSRM car snapshots from a 2026-12-16 OSM snapshot, not field travel times; 2026-12-19 retrieval is recorded in manifest/evidence. The 30-minute threshold is **not an approved project rule**. Full per-candidate routes, coordinates and evidence are in the HTML report below.

## 3. Designation and provenance validation

**Raw source preservation:** three official PDFs and one official directory API snapshot were copied unchanged into `data/raw/`; all 12 raw documents/snapshots + 1 curated draft source = **13 `source` rows**. SHA-256 and byte length checks pass against `data/raw/manifest.json` (12/12 raw documents + all derived/curated artifact hashes). Original files were not modified.

| New raw document (manifest key / source_id) | Raw copy | Pages / size | Date / reference | SHA-256 |
|---|---|---|---|---|
| G.O.(Ms) No.46, `go46_2022` (10) | `data/raw/trauma_orders/hfw_e_46_2022.pdf` | 13 pp., 687,458 B | G.O.(Ms) No.46 dated 03.02.2022 (Nammai Kaakkum 48 / Innuyir Kappom Thittam process, guidelines, logo/boards; includes aggregate counts, not an individual facility list) | `966e91e1751afb04219e1229701a46bbe152d7dac60c40df159a9fb0d3c0a945` |
| Feasibility Study Report, `fsr_nh4_2011` (11) | `data/raw/nhai/Feasibility_Report_1.pdf` | 242 pp., 7,132,907 B | RITES/HW/6682-30/FSR/Executive Summary R3, Feb 2011; NH-4 Poonamallee–Walajapet Km 13.800–106.800 (93 km), existing tolls Km 37.800 / 104.900 | `72b55959f38df5ff39068a1788c4ecd8995ea3944761b9b4ddea54857834c298` |
| EOI Highway Nest (Mini), `eoi_ro_chennai_2018` (12) | `data/raw/nhai/2_EOI-HWNMini_Toilet_ROChennai__1_.pdf` | 23 pp., 433,264 B | EOI 4th call, bid submission 11.05.2018; Annexure-A p.12 / Annexure-E p.18 toll plazas Km 37/8 and Km 104/990 | `b7f4b6e521aaeec2f3e67e20b87ebf797307e0e1d4d2b979790ae939d9ab4125` |
| NK48 directory API JSON, `nk48_directory_api` (13) | `data/raw/nk48/nk48_hospitals_api_2026-12-19.json` | 773 rows, 243,897 B | `https://chtn.cmchistn.com/api/v1/nk48-hospitals/?json=true`; all API record `created_on/updated_on` = 2026-06-25 12:31:23; snapshot retrieved 2026-12-19 | `3099582bb13c6d0f33d192292da560d89539ebb13d0038568e6138ffba9a05e3` |

Public URLs are recorded in the manifest: G.O.46 `https://cms.tn.gov.in/cms_migrated/document/GO/hfw_e_46_2022.pdf`; FSR `https://nhai.gov.in/nhai/Doc/10Mar11/Feasibility%20Report.pdf`; EOI `https://nhai.gov.in/nhai/sites/default/files/tender/OtherDocuments/2_EOI-HWNMini_Toilet_ROChennai__1_.pdf`; NK48 API URL above. Phase 1 documents retain `retrieved_on=2026-12-18`; Phase 2 documents/snapshot use `2026-12-19`.

**Date semantics now explicit in manifest (`date_semantics`):**
- `source_date` in `hospitals.csv` = **retrieval date of the primary evidence** for that draft row (2026-12-18 for H001–H015; 2026-12-19 for H016–H120). It is **not** publication date, effective date or manual verification date.
- `document_date` / `reference` = publication/issue/API record date where known; PDF metadata creation dates (e.g. 2011-03-09, 2018-04-27, 2025-04-25) are recorded separately and not equated to publication.
- `effective_on` = designation effective date only where stated by extracted source; left blank when not stated.
- `manual_verification_date` is **not recorded**; human verification is pending.

**NK48 directory cleaning/selection (`scripts/curate_nk48.py`, audit files in `data/raw/derived/`):**
- Raw rows preserved: **773** (`nk48_hospitals_clean.csv`); excluded rows audited: **653** (`nk48_excluded_rows.csv`); rows with any anomaly flag: **169** (`nk48_anomaly_inventory.csv`).
- Coordinate validation: **744 valid**, **29 invalid** (8 blank, 4 non-decimal/format e.g. degree marks, 17 outside Tamil Nadu bounds incl. swapped/foreign coordinates). Invalid rows are excluded and listed in the HTML/report.
- Target districts: Chennai, Chengalpattu, Kancheepuram, Tiruvallur, Ranipet, Vellore, Tiruvannamalai, Tirupattur. District variants trimmed/normalised (e.g. Chengalpet→Chengalpattu, Kanchipuram→Kancheepuram, Thiruvallur→Tiruvallur, Thiruvannamalai→Tiruvannamalai, Thirupattur→Tirupattur); raw fields retained.
- Target-district valid rows: **138**; **120 active** after coordinate precision ≥3 decimals on both axes, no shared identical coordinate, and ≤45 km from district valid-coordinate median; **18 held out/flagged** (14 far >45 km, 4 low precision, 3 shared-coordinate overlapping; unique rows 18). E.g. held row 210 Melmaruvathur (60.1 km from median), row 252 MIOT Kancheepuram (2 dp), row 204 Tambaram (2 dp), row 575 Sundaram Sholinghur (shared coordinate/far).
- Duplicate raw entity code `H_21147` on rows 453/454 retained/flagged, not silently dropped. 13 active rows had nearby active facility ≤500 m and are flagged, **not merged**. Shared identical coordinates elsewhere are flagged in the audit inventory.
- Active rows: 15 matched to Phase 1 entities H001–H015 (separate NK48 designation added; hospital row not duplicated) and 105 new H016–H120. Omandurar row 224 (`Govt Super Speciality Hospital, Omandur`) is a separate candidate **H040**, ~315 m from H004, flagged possible campus overlap — not merged. IOG Egmore row 226 is separate **H041**, ~176 m from H006 ICH — not merged.
- **No capability inference:** NK48/TAEI directory membership records scheme/level only. `is_emergency=1` remains the Phase 1 draft default for H001–H015 only; for NK48-only rows `is_emergency=0` means **not asserted**, not proof of absence. No phone, emergency capability, availability or clinical readiness is inferred.

**Separate designation records (`data/curated/designations.csv`, 135 rows):**
- **TAEI:** 15 rows (one per H001–H015). Levels 1/2/3 = 5/4/6. 9 rows carry `effective_on=2020-11-02` from G.O.443 context; 6 TAEI rows (H007, H009, H011, H012, H014, H015 — TREval-only Level 3 candidates) have blank `effective_on` and order refs explicitly marked unverified; their G.O. level order is not supplied.
- **NK48:** 120 rows (one per H001–H120). Levels 1/2/3 = 34/39/47. `order_ref` states the NK48 official directory API row/source; `effective_on` is blank for all 120 because the directory snapshot does not state an effective date (G.O.46 supplies process/guidelines, not a facility-by-facility effective date list).
- **Known designation conflicts still open:** G.O.443 Annexure I Sl.6 Kilpauk/Royapettah wording vs TREval; H003 TAEI L1 / H005 TAEI L2 kept as draft resolution; Omandurar duplicate/nearby rows (H004 TAEI L2 + NK48 L1 vs separate H040 NK48 L1); G.O.443 OCR ambiguity on some Annexure rows; missing G.O.(Ms) No.442 dated 11.10.2021, G.O.231 dated 22.06.2017 and G.O.179 dated 14.05.2018; no supplied official copy resolving TREval-only levels. These are not silently reconciled.

## 4. Remaining uncertainties and limits

1. **No hospital is verified.** All 120 rows have `coords_checked=0`, `phone_verified=0`, blank phone; `name_ta` blank. Candidate coordinates are OSM/directory points, not confirmed entrances. The HTML report is a static checklist, not a verification log and does not alter data.
2. **Identity/coordinate conflicts requiring human map checks:** H004 Omandurar campus/block/identity unresolved (directory rows 220 vs 224; H040 separate ~315 m); H005 Royapettah NK48 point ~3.2 km from Phase 1 OSM candidate; H009 NK48 point ~1.9 km away; H012 NK48 point ~758 m away near UPHC/clinic and endpoint snapping; H015 NK48 point ~6.9 km away; H006 is a paediatric facility — child age eligibility is a **clinical escalation only**, not encoded as an M1 routing rule. Other matched rows have small offsets (~60–412 m; H014 ~412 m with district/name check) and remain unverified.
3. **Emergency capability, phones and availability are unverified.** `is_emergency=0` on NK48-only candidates is not evidence of absence; `is_emergency=1` on Phase 1 candidates is a draft default. Scheme designation is not current availability/capability or treatment-coverage evidence.
4. **Geometry remains a calibrated draft.** Not an official NHAI alignment and not exact official chainage; anchor residuals up to −213.8 m remain; endpoints/off-ramps and five demand points need map checks; no official black-spot dataset → all `black_spot` NULL. H012 2.1 s anomaly was a provisional endpoint-snapping artifact; calibrated geometry gives 3.4 min, but the H012 directory conflict remains.
5. **Reachability is modelled, not observed.** 30-min proxy is not approved; 360 OSRM routes are local snapshot evidence; day/night multipliers remain `1.0` placeholders; `tests/field/legs.csv` does not exist (M1-10 field timing not done). No live traffic or field travel-time claim.
6. **Designation evidence gaps** remain: G.O.443 legible Annexure copies, G.O.442 (2021), G.O.231 (2017), G.O.179 (2018), facility-level NK48 effective/renewal status (including after 10 January 2027, OQ-9) and PM RAHAT/NK48 interaction (LR-05/OQ-10) are not resolved.
7. **Clinical/legal/i18n approvals remain pending.** `config/rules.yaml` stays `draft`/`0.1-demo`; no named clinician has approved triage or destination rules; 20 cases have blank expected colours; `docs/legal_checklist.md` LR-02..LR-05 are PENDING (and LR-01/LR-06 open); Tamil translations are draft awaiting native/Tamil layout/accessibility review (M1-12/M4); `name_ta` is blank for all hospitals; only 15/120 hospitals have address text.
8. **Field/routing checks not run:** 5 demand-point map checks are PENDING; 10 routing cross-check rows in `tests/field/routing_check.csv` remain `NOT_RUN` with blank reviewer/evidence fields; no status has been auto-marked.

## 5. Human verification report location

**`docs/m1_hospital_verification.html`** (698,767 bytes, static read-only; regenerated by `scripts/build_verification_report.py` on 2026-12-19).

It covers all **120 final candidates H001–H120** with:
- ID, draft name, candidate coordinates, Google Maps and OpenStreetMap links;
- campus/entrance notes and known uncertainty/conflict flags (including Omandurar H004/H040, Royapettah 3.2 km, H009 1.9 km, H012 758 m, H015 6.9 km, H006 paediatric clinical escalation);
- ownership/emergency-service evidence with explicit unverified/not-asserted caveats;
- separate TAEI/NK48 designations, levels, order refs, source text/page references, blank-vs-filled effective dates;
- source-document/provenance table (all 12 raw docs with links, dates, pages, retrieval) and NK48 anomaly/held/invalid tables;
- corridor before/after calibration table and anchor evidence, **5 demand-point map checks** (P0150/P0350/P0550/P0800/P1050 F/R pairs) all PENDING, and **10 routing map cross-check slots** all `NOT_RUN`/PENDING;
- per-candidate confirm/reject/correct-coordinate radio options and reviewer/notes/date fields, **none pre-selected or auto-marked** (`data-status="PENDING"`; 120 PENDING badges).

Companion evidence: `docs/data_quality_report.md` (data quality/coverage/limits), `data/raw/manifest.json` (provenance/hash/date semantics), `data/raw/derived/m1_corridor_calibration.json`, `data/raw/derived/m1_osrm_reachability_phase2.json`, `data/raw/derived/nk48_selection_summary.json`, and NK48 audit CSVs.

## 6. Clinical review packet location

- **`docs/clinical_review.md`** — DRAFT not clinically approved; prepared for a **30-minute clinician review**. Contains concise reviewer questions, draft Q1–Q5 wording, T01–T11 tile wording against G.O.46 criteria, draft destination/capability rules, **unresolved decisions CQ-01…CQ-14 / OQ-4…OQ-8**, clinical vs engineering assumptions kept separate, data caveats, and a blank sign-off record (reviewer UNASSIGNED; no approvals recorded).
- **`tests/field/cases.csv`** — 20 fictional scripted cases (`C01`–`C20`) with `case_id,description,answers_json,expected_colour,doctor_notes`. `answers_json` is pre-filled (covering casualties one/two/three_plus/unsure, awake/breathing/canWalk yes/no/unsure, and all T01–T11 tiles incl. all-11 and zero-tile cases). **`expected_colour` and `doctor_notes` are intentionally blank** pending the clinician.
- **`config/rules.yaml`** remains `version: "0.1-demo"`, `status: draft`, `approved_by: null`, `approved_on: null`; `packages/engine/src/triage.ts` is not rewritten pending review. The app remains DEMO/not for real emergencies until LR-01 and other gates are recorded.

## 7. Files modified / created and verification results

**Modified tracked files (M1):**
- `config/corridor.yaml` — id `corridor-x` retained; name/comment updated to OSRM-calibrated draft.
- `pipeline/corridor.py` — calibrated draft geometry/docstrings and existing corridor logic; `pipeline/ingest.py` — Phase 1 ingest logic retained/unchanged contract.
- `config/i18n/en.json`, `config/i18n/ta.json` — completed 19 content keys in both languages + `_status` (Tamil draft; clinical text marked draft); parity check passes.
- `tests/python/test_m1.py`, `tests/python/test_cli.py` — updated M1 Phase 2 counts (sources 13, hospitals 120, designations 135; mixed retrieval dates; calibrated spacing ~998.9 m/official km).
- `tests/field/routing_check.csv` — 10 rows retained `NOT_RUN`; notes updated to reference calibrated draft geometry/HTML, no reviewer/evidence fabricated.
- Pre-existing modified `.gitignore` was **not** touched by this task.

**New curated/raw/derived artifacts:**
- `data/curated/hospitals.csv` (120 draft rows), `data/curated/designations.csv` (135 rows), `data/curated/corridor.geojson` (calibrated draft `corridor-x`).
- `data/raw/manifest.json` (12 documents + curated draft source; derived/curated hashes; `date_semantics`; `phase2_retrieval_date`).
- New raw copies: `data/raw/trauma_orders/hfw_e_46_2022.pdf`, `data/raw/nhai/Feasibility_Report_1.pdf`, `data/raw/nhai/2_EOI-HWNMini_Toilet_ROChennai__1_.pdf`, `data/raw/nk48/nk48_hospitals_api_2026-12-19.json` (plus Phase 1 raw copies preserved).
- Derived audit/evidence (under `data/raw/derived/`): `nk48_hospitals_clean.csv`, `nk48_excluded_rows.csv`, `nk48_anomaly_inventory.csv`, `nk48_active_candidates.csv`, `nk48_selection_summary.json`, `phase1_hospitals.csv`, `phase1_designations.csv`, `corridor_provisional_phase1.geojson`, `corridor_osrm_provisional_raw.json`, `corridor_osrm_calibrated_raw.json`, `m1_corridor_calibration.json`, `m1_osrm_reachability_phase2.json`, `m1_osrm_reachability.json` (Phase 1 preserved), `treeval_2024_25_taei_inventory.csv`.
- Reproducible scripts: `scripts/calibrate_corridor.py`, `scripts/curate_nk48.py`, `scripts/collect_reachability_phase2.py`, `scripts/update_manifest_phase2.py`, `scripts/build_verification_report.py`, `scripts/check_i18n.py`.
- Docs: `docs/m1_hospital_verification.html`, `docs/clinical_review.md`, `docs/data_quality_report.md`, `docs/legal_checklist.md` (LR-02..LR-05 PENDING), `docs/m1_verification_report.md` (this final report), `docs/m1_phase1_verification_report.md` (Phase 1 archive), `docs/todo/M1_TODO.md` (Phase 2 status note + completed artifact boxes).
- Tests/field: `tests/python/test_m1_phase2.py` (10 regression tests), `tests/field/cases.csv` (20 cases).

**Database (`data/out/golden.db`, regenerated via CLI):** `python -m pipeline ingest` → `sources=13 hospitals=120 designations=135 rule_set=0.1-demo(updated) possible_duplicate_pairs=0 review_queue=120`. `python -m pipeline corridor` → `corridor-x`, `km=13.8-107.091`, `demand_points=188 (stored=188)`, `utm=EPSG:32644`, `no official black-spot dataset; black_spot=NULL`. DB checks: 13 source, 120 hospital, 135 designation, 1 corridor, 188 demand_point, 0 rows with non-NULL black_spot, 1 draft `rule_set 0.1-demo` (`approved_by` NULL), 0 rows with `coords_checked=1 OR phone_verified=1`; H004 has separate NK48 L1 and TAEI L2 rows.

**Verification commands run (latest):**
- `.venv\Scripts\python -m pytest -q` → **449 passed, 1 warning** (Starlette TestClient httpx deprecation warning; includes 10 new Phase 2 tests; baseline Phase 1 was 439).
- Targeted `tests/python/test_m1.py tests/python/test_m1_phase2.py tests/python/test_cli.py -q` → **68 passed**.
- `.venv\Scripts\python scripts\check_i18n.py` → **19 content keys match, no empty values**.
- `.venv\Scripts\ruff.exe check scripts/build_verification_report.py scripts/calibrate_corridor.py scripts/check_i18n.py scripts/collect_reachability_phase2.py scripts/curate_nk48.py scripts/update_manifest_phase2.py tests/python/test_m1.py tests/python/test_m1_phase2.py tests/python/test_cli.py pipeline/corridor.py pipeline/ingest.py` → **All checks passed!**
- Raw/derived/curated SHA-256 consistency checked by tests against `data/raw/manifest.json`; OSRM reachability evidence records 360/360 route success; i18n parity script rejects missing/empty keys in its regression test.

**Not touched:** M2-owned `pipeline/routing.py`, `pipeline/gap.py`, `pipeline/pack.py`, `api/`, `web/`, `data/raw/osm/`; pre-existing modified `.gitignore`; pre-existing untracked generated `data/out/gaps/corridor-x/` and `data/out/packs/corridor-x/`; original Downloads PDFs. No commit/push/stage. Remaining known lint issues in unrelated pre-existing scripts `scripts/export_openapi.py` and `scripts/seed.py` were left untouched.

## 8. Consolidated exact human actions required

All items below require a **named human** to act and record evidence; nothing is auto-marked.

1. **Map-check all 120 hospital candidates (blocking for `coords_checked=1`):** use `docs/m1_hospital_verification.html` per card (Google Maps/OSM links, campus/entrance notes, flags). Confirm facility identity, exact campus/block and usable entrance; reject or correct lat/lon with reviewer/timestamp/notes/evidence. Prioritise: **H004/H040 Omandurar** campus/block/duplicate resolution; **H005** 3.2 km conflict; **H009** 1.9 km; **H012** 758 m conflict + endpoint snapping; **H015** 6.9 km; **H003/H005** Kilpauk/Royapettah wording; **H006** child age eligibility (clinical escalation only); **H001/H002/H003/H007/H008/H010/H011/H013/H014** matched-point offsets. Only after a real map check should `coords_checked=1` be set and `data/curated/hospitals.csv` updated; re-run `python -m pipeline ingest` (ingest preserves human flags). Do not auto-mark.
2. **Verify phones and emergency information:** call/check official hospital/Health Department numbers; enter only verified numbers with `phone_verified=1` (else leave blank/0). Do not infer current emergency capability or availability from NK48/TAEI membership.
3. **Resolve designations/source conflicts:** obtain and read legible official copies of **G.O.(Ms) No.443** Annexures (OCR ambiguity/Kilpauk-Royapettah/Omandurar duplicates), **G.O.(Ms) No.442 dated 11.10.2021**, **G.O.231 dated 22.06.2017**, **G.O.179 dated 14.05.2018**, and any order underpinning TREval-only TAEI Level 3 entries H007/H009/H011/H012/H014/H015. Record exact order refs/effective dates in `data/curated/designations.csv` or keep marked unverified. Obtain official NK48 facility/effective/renewal evidence (OQ-9 after 10 January 2027) and PM RAHAT interaction analysis (LR-05/OQ-10) before any coverage/entitlement statement.
4. **Corridor/map checks:** independently inspect the calibrated geometry endpoints/approach and confirm or correct the 5 demand points in HTML section 3 (P0150/P0350/P0550/P0800/P1050 F/R) on a map; confirm H012 endpoint snapping. Complete the 10 `tests/field/routing_check.csv` slots only after a human desk-map/route comparison, entering reviewer/time/evidence and real values; keep `NOT_RUN` until then. Decide with M2 whether to accept the documented calibrated draft geometry (not official alignment; anchor residual up to −213.8 m) or obtain official NHAI alignment; confirm F/R labels. If official MoRTH/NHAI black-spot data is obtained, configure it and re-run corridor with review; otherwise keep all `black_spot` NULL.
5. **Clinical review (30 minutes, named doctor/ER-trauma reviewer):** review `docs/clinical_review.md`, `config/rules.yaml`, `packages/engine/src/triage.ts`, Q1–Q5 and T01–T11 wording; record decisions on OQ-4 (20/25/30 km), OQ-5, OQ-6, OQ-7, OQ-8, capability assumptions and "Not sure" branches. Fill `expected_colour` and `doctor_notes` for all 20 rows of `tests/field/cases.csv` **before** running them through the app; record reviewer name/date/signature in `docs/clinical_review.md`. Keep rules `draft`/`0.1-demo` and app in demo mode until sign-off; then run the 20 cases and verify none is rated below the doctor's colour.
6. **Legal review:** qualified counsel/owner complete **LR-02** (medical-device/regulatory status), **LR-03** (user disclaimers, data handling, DPDP/retention/security, third-party map/OSRM/API terms/licences), **LR-04** (current Section 134A Motor Vehicles Act Good Samaritan wording verification), **LR-05** (PM RAHAT + NK48 interaction; no entitlement until checked), plus open LR-01/LR-06, recording reviewer/decision/conditions/signature in `docs/legal_checklist.md`. No legal clearance or entitlement is claimed now.
7. **Field travel-time observations (M1-10):** safely/lawfully time 8–10 road legs as a passenger into `tests/field/legs.csv`; only with an approved calibration method change `config/speeds.yaml` day/night multipliers (currently `1.0` labelled placeholders).
8. **Tamil/localisation and accessibility:** native/Tamil reviewer verify `config/i18n/ta.json` drafts, fill `name_ta` for all 120 hospitals (currently blank) and review `dir_labels`/clinical strings; pair with M4 for 320 px layout, accessibility and e2e checks (M1-12).
9. **Records, QA and repo hygiene:** record actual `manual_verification_date`/evidence only after checks; re-run `python -m pipeline ingest`, `python -m pipeline corridor`, `scripts/build_verification_report.py`, `scripts/check_i18n.py`, ruff on M1 files and full pytest; review `git status` and stage/commit intentionally (exclude pre-existing `.gitignore` and generated `data/out/...` unless deliberate); open PR/team review. Do not push/deploy or enable real emergency use without gate sign-off.
