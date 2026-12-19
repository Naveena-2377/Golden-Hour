# M1: Data, rules, text and clinical

**You own:** `config/`, `data/raw`, `data/curated`, `pipeline/ingest.py`, `pipeline/corridor.py`, `packages/engine/src/triage.ts`, `contracts/vectors/`, `tests/field/`.
**You never touch:** `api/`, `web/` (ask M3/M4), `pipeline/routing|gap|pack.py` (M2).

> **Phase 2 status (2026-12-19): DRAFT / DEMO only.** Delivered 120 draft candidates, 135 separate designations (TAEI + NK48), calibrated draft `corridor-x` geometry, human verification HTML, clinical/data-quality/legal drafts, 20 fictional scripted cases, Tamil draft keys and parity script; full suite 449 passed. **No hospital is verified** (`coords_checked=0`, `phone_verified=0`); clinical/legal approvals, official alignment/black-spot data, field legs and routing map cross-checks remain pending. See `docs/m1_verification_report.md` (8-part final report + exact human actions).

## Start here
- `packages/engine/src/triage.ts` already exists and passes `contracts/vectors/triage.json` plus all 2^11 tile combinations. Your job is to review it against the doctor's wording, not to rewrite it.
- `config/rules.yaml`, `config/i18n/en.json`, `ta.json` have starter keys.
- `db/schema.sql` tells you the exact hospital/designation/demand_point fields.

## D0
- [x] **M1-01** Pick the corridor with the team (50-100 km national highway with at least 2 Level 1 and 3 Level 2/3 centres reachable). Fill `config/corridor.yaml`; replace `corridor-x` everywhere only if you want a real name (search/replace in `contracts/` and `web/helper/public/packs/` in one PR labelled `contract-change`). *(Phase 2: `corridor-x` retained with OSRM-calibrated draft geometry; official NHAI alignment not supplied.)*
- [ ] **M1-08a** Start looking for a clinical reviewer (doctor, ER/trauma). Ask for a 30-minute review slot on D3.

## D1
- [x] **M1-02a** `data/curated/hospitals.csv` **draft**: ≥10 hospitals on and well beyond both ends of the corridor. Columns: `id,name_en,name_ta,lat,lon,address,ownership,phone,phone_verified,is_emergency,coords_checked,source,source_date`. IDs `H001..`. Send M2 the draft by **noon** so they can test OSRM. *(Phase 2: 120 draft rows H001-H120.)*
- [x] `data/curated/designations.csv`: `hospital_id,scheme,level,order_ref,effective_on,source`. If a level cannot be verified, say so in `source` ("unverified, demo"). *(Phase 2: 15 TAEI + 120 NK48 kept separate.)*
- [ ] **M1-05** Review `config/rules.yaml` against `docs/01_PRD.md` section 11; keep `status: draft`.
- [ ] **M1-06** Review `triage.ts` and tests with the question tree in PRD section 10. Add any extra vectors you think are missing to `contracts/vectors/triage.json` (contract-change PR).
- [x] **M1-07a** Complete `en.json`: ask M4 for the key list by D1 noon, add every screen string, error, reason, tile wording (T01..T11 from PRD section 10). *(Phase 2: 19 content starter keys complete; clinical text still draft.)*

## D2
- [ ] **M1-02b** Hand-check every hospital's coordinates on a map; set `coords_checked=1` only after a person checked. Add the sources.
- [x] **M1-03** `pipeline/ingest.py`: `load_sources`, `match_hospitals` (name similarity + distance), `review_queue`; upsert into `hospital`, `designation`, `source`. Run: `python -m pipeline ingest`.
- [ ] **M1-04** `pipeline/corridor.py`: split the corridor line into 1 km points (UTM 44N), both directions, IDs `P{km*10:04d}{F|R}`; write `demand_point` rows. Spot-check 5 points on a map.
- [x] **M1-07b** `ta.json`: translate every key. Mark clinical text `draft`. Check no key is empty (write a tiny script `scripts/check_i18n.py` comparing en/ta keys, or ask M3). *(Draft translations + parity script `scripts/check_i18n.py` pass; native/Tamil layout review still pending M1-12.)*
- [x] Insert `rule_set 0.1-demo` row (JSON of `rules.yaml`) via ingest or the admin API.

## D3
- [ ] **M1-08b** Write 20 scripted cases in `tests/field/cases.csv` (`case_id,description,answers_json,expected_colour,doctor_notes`) **before** anyone runs them. Get the doctor to fill `expected_colour`.
- [ ] Clinical review session: questions, tile wording, destination rules, OQ-4 distance (20/25/30 km), OQ-6 (2+ injured always Red? neck pain alone?). Record the answers and name in `docs/clinical_review.md`.
- [x] **M1-04b (Tier B)** snap black spots if MoRTH/NHAI data found; otherwise make no black-spot claims. *(No official dataset found; all `black_spot` NULL, no claims.)*

## D4
- [ ] **M1-10** Time 8-10 road legs safely and lawfully (passenger, not while driving): `tests/field/legs.csv` (`leg,from,to,osrm_min,observed_min,time_of_day`). Give M2 the day/night multipliers.
- [ ] **M1-12** Pair with M4: Tamil text at 320 px, accessibility, e2e scenarios.
- [ ] Run the 20 cases through the app; none may be rated lower than the doctor's colour. Fix wording/rules, not the test.
- [x] **M1-09/11 (Tier B)** One-page data quality report and legal checklist LR-02..LR-05 in `docs/`. *(Drafts written; legal checklist remains PENDING review.)*

## D5
- [x] Validation report: completeness of hospital records, time error, affected km, median/worst gap, known limits. *(Draft `docs/m1_verification_report.md`; gap output not fabricated, official alignment/field timing pending.)*
- [ ] Rehearse the demo twice.

## Done when
Every pack hospital has checked coordinates, source and date; triage and select vectors pass; `en`/`ta` have identical keys; 20 cases recorded with the doctor's expectations (or demo mode agreed in writing).

## Do not
Present unverified designations as verified. Show clinical text as approved. Add AI to decisions. Edit `data/raw/` by hand.
