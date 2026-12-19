# M1 Phase 1 Verification Report — NH-48 Maduravoyal–Walajapet (provisional)

- Prepared: 2026-12-19 (retrieval date recorded for supplied sources: 2026-12-18)
- Corridor: `corridor-x`, provisional NH-48 Maduravoyal–Walajapet
- Branch / base: `feature/member-2`, HEAD `b88de9e` (no commit/push made)
- Status: **draft / provisional** — all hospital rows remain `coords_checked=0`, `phone_verified=0`; rules remain `draft`; no clinical claims are approved.

---

## 1. Documents processed, provenance and missing sources

All eight supplied PDFs were copied byte-for-byte into `data/raw/`, with checksums, page references, extraction notes and retrieval date in `data/raw/manifest.json`. Originals in the user's `Downloads` folder were not modified. `data/raw/osm/` was not edited.

| # | Source ID | Raw copy | Pages | Date / reference | Key pages and use |
|---|---|---|---|---|---|
| 1 | `treeval_2024_25` | `data/raw/trauma_orders/TREval-Report-220425.pdf` | 68 | 2024–25 report; PDF metadata 2025-04-25 | pp.1–2, 6–8, 46–50. Annexure 1 TAEI inventory extracted to `data/raw/derived/treeval_2024_25_taei_inventory.csv`: 111 rows = 13 Level I, 31 Level II, 67 Level III. Annexure 2 starts p.50. |
| 2 | `go443_2020` | `data/raw/trauma_orders/G.O.443_UpgradationandStrengtheningoftraumacarecenters0.pdf` | 15 | G.O.(Ms) No.443 dated 02.11.2020 | pp.1–5 order; pp.7–8 Annexure I (13 Level-I institutions); pp.9–10 Annexure II (29 Level-II institutions). Scanned/rotated; OCR checked against page images where legible. |
| 3 | `go41_2020` | `data/raw/trauma_orders/TAEI-G.O.No_.41-HR-dt5.2.20-4.pdf` | 14 | G.O.(Ms) No.41 dated 05.02.2020 | pp.1–5 text; pp.6–9 Annexure I list of 39 TAEI centres (9 MCH, 27 DHQH, 3 TK/taluk). HR/posts order, **not** a level-designation order. |
| 4 | `go32_2021` | `data/raw/trauma_orders/G.O.(Ms)No.32_20210.pdf` | 2 | G.O.(Ms) No.32 dated 27.01.2021 | Amends G.O.443: deletes Rs.10,00,000 civil modification from Pudukottai Annexure II Sl.7 and adds it to Thiruvarur Sl.6. No level change. |
| 5 | `go410_2021` | `data/raw/trauma_orders/GO_410_(AMENDMENT_GO_443)0.pdf` | 6 | G.O.(Ms) No.410 dated 20.09.2021 | Amends G.O.443: DMS/TNMSC budget transfer, para 5(x) DME training funds, substituted HR Annexure/pay bands, re-appropriation. No institution level change identified. |
| 6 | `go55_2023` | `data/raw/trauma_orders/G.O-No-55--083.pdf` | 8 | G.O.(Ms) No.55 dated 21.02.2023 | pp.1–6 order; pp.7–8 Annexure II Year 4 (2022–23) recurring operational cost: RGGGH Rs.10,00,000; 37 institutions Rs.3,00,000; DHQH Erode/Kancheepuram/Cuddalore/Perambalur Rs.1,50,000; Pattukottai Rs.1,50,000 under G.O.(Ms) No.442 dated 11.10.2021. |
| 7 | `rfp_nh48_om` | `data/raw/nhai/RFP_Volume-II_NH-48_OM.pdf` | 8 | NHAI/PIU-Kancheepuram/O&M-NH-48/2022-23/01 (RFP 2022-23) | pp.1–2: routine maintenance Maduravoyal–Sriperumbudur Km 13/800–37/000; incident management Maduravoyal–Walajapet Km 13/800–107/091; span 93.291 km; BOQ Rs.1,27,63,068 excl. GST. No geometry map. |
| 8 | `pim_south_zone` | `data/raw/nhai/NHAI_WSA_Sites_PIM_SOUTH_ZONE.pdf` | 47 | NHAI Wayside Amenity PIM South Zone; metadata 2021-02-26 | p.2 and p.10: NH-48 site "Chennai to Vellore/NH48/50+800/LHS/Kancheepuram/Tamil Nadu"; anchor 12.921900, 79.874400; 3.15 Ha; used only as a sanity check. |

Checksums and exact byte lengths are in `data/raw/manifest.json`. A derived artifact `data/raw/derived/m1_osrm_reachability.json` records the 45 local OSRM route checks; it is machine-generated evidence, not a live travel-time claim.

**Not supplied / missing:**

- G.O.(Ms) No.46 (Feb 2022), referenced by the PRD — **not supplied**. No `NK48` designations were created.
- G.O.(Ms) No.442 dated 11.10.2021, referenced by G.O.55 for Pattukottai — **not supplied**.
- Precursor orders G.O.231 dated 22.06.2017 and G.O.179 dated 14.05.2018, referenced inside G.O.41 — **not supplied**.
- Official NHAI alignment/chainage geometry and any official MoRTH/NHAI black-spot dataset — **not supplied**. No black-spot claims are made; all `demand_point.black_spot` values are `NULL`.
- Field evidence (road legs, completed 20 cases, routing check), clinical review record, data-quality report, and legal checklist LR-02..LR-05 — still pending.

## 2. Provisional corridor verdict and evidence

**Verdict: passes the provisional reachability screen, but only under a documented proxy; the corridor and chainage mapping remain provisional.**

- Official chainage range from NHAI RFP pp.1–2: **13.800–107.091 km**, official span **93.291 km**. The chainage reference is *not* an OSRM or OSM distance.
- Geometry: `data/curated/corridor.geojson` uses an OSRM car route between approximate Maduravoyal and Walajapet endpoints from the local OSM Geofabrik Southern Zone snapshot (2026-12-16) via OSRM v5.26.0.
  - OSRM route summary: 97,140.2 m, 4,199.4 s (~70.0 min).
  - LineString Haversine length (stored): **97,112.8 m**.
  - Difference from official span: **+3,821.8 m (+4.1%)**.
- Direction labels: `F` = increasing km, towards Walajapet; `R` = decreasing km, towards Maduravoyal. `config/corridor.yaml` keeps corridor id `corridor-x`.
- Geometry orientation: starts near Maduravoyal (`[80.167006, 13.062993]`) and ends near Walajapet (`[79.356815, 12.924798]`), so increasing geometry fraction corresponds to increasing km.
- Demand points: 188 rows = 94 integer km values (14..107) × 2 directions (`F`, `R`); positions interpolated in **UTM zone 44N (EPSG:32644)** then transformed to WGS84. Position coordinates are shared between the F/R pair; direction is travel direction, not a different point location. IDs follow `P{km*10:04d}{F|R}` (e.g. `P0140F`, `P1070R`).
- Because geometry length (97.113 km) differs from official chainage span (93.291 km), integer chainage positions are mapped linearly by official chainage fraction onto the provisional geometry. Average spacing is therefore ~1.041 km along geometry, not 1.000 km of OSRM/OSM distance; this is intentional and not an equation of OSRM distance with official chainage.
- Independent anchor check — NHAI PIM p.10 anchor 12.921900, 79.874400 (official km 50+800):
  - Projected onto provisional geometry at 37,801.9 m along route (38.93% of geometry); nearest line distance 45.9 m.
  - Official fraction = (50.800−13.800)/93.291 = 39.661%; uniform mapping onto geometry would place it at 38,515.8 m.
  - Difference: **−713.9 m** along geometry vs uniform assumption. This is consistent with real road/chainage non-uniformity and confirms the mapping must not be presented as an official chainage-to-geometry calibration.
- Black spots: optional `snap_black_spots` exists in `pipeline/corridor.py`; with no official dataset, `load_black_spots()` returns `[]` and every stored row has `black_spot = NULL`.

## 3. Hospital shortlist, designations and reachability

Fifteen real government TAEI facilities are drafted in `data/curated/hospitals.csv`; `data/curated/designations.csv` holds one `TAEI` designation per hospital. All rows: `ownership=gov`, `coords_checked=0`, `phone_verified=0`, `phone` blank, `source_date=2026-12-18`. Coordinates are OSM/Nominatim/Overpass candidates, not verified entrances. Private CMC Vellore was **not** included (no official TAEI designation in supplied orders).

OSRM reachability proxy (documented assumption, not an approved project rule): for each hospital, the three straight-line-nearest integer-km demand-point positions were queried by a local OSRM car route (`point -> hospital`); 45/45 queries returned `code=Ok`. Minimum driving duration among those three is shown below. **Reachable** below means minimum OSRM duration ≤30 min from a nearby integer-km corridor point.

| ID | Facility (draft `name_en`) | Facility level (draft) | Candidate lat, lon | Nearest checked point km | Min OSRM min | OSRM km | Map link |
|---|---|---|---|---|---:|---:|---:|---|
| H001 | Rajiv Gandhi Government General Hospital, Chennai | 1 | 13.0806, 80.2773 | 15 | 14.0 | 14.5 | [OSM](https://www.openstreetmap.org/?mlat=13.0806077&mlon=80.2773314#map=17/13.0806077/80.2773314) |
| H002 | Government Stanley Medical College Hospital, Chennai | 1 | 13.1064, 80.2839 | 15 | 16.6 | 17.7 | [OSM](https://www.openstreetmap.org/?mlat=13.1064191&mlon=80.2838792#map=17/13.1064191/80.2838792) |
| H003 | Government Kilpauk Medical College Hospital, Chennai | 1 | 13.0786, 80.2433 | 15 | 10.7 | 10.6 | [OSM](https://www.openstreetmap.org/?mlat=13.0785984&mlon=80.2433369#map=17/13.0785984/80.2433369) |
| H004 | Government Omandurar Medical College Hospital, Chennai | 2 | 13.0673, 80.2751 | 15 | 14.3 | 14.5 | [OSM](https://www.openstreetmap.org/?mlat=13.0673306&mlon=80.2750872#map=17/13.0673306/80.2750872) |
| H005 | Government Royapettah Hospital, Chennai | 2 | 13.0545, 80.2651 | 15 | 15.8 | 15.6 | [OSM](https://www.openstreetmap.org/?mlat=13.0544912&mlon=80.2651496#map=17/13.0544912/80.2651496) |
| H006 | Institute of Child Health and Hospital for Children, Egmore, Chennai | 2 | 13.0735, 80.2570 | 15 | 12.4 | 12.6 | [OSM](https://www.openstreetmap.org/?mlat=13.0735496&mlon=80.2570250#map=17/13.0735496/80.2570250) |
| H007 | Government Peripheral Hospital, Periyar Nagar, Chennai | 3 | 13.1153, 80.2234 | 15 | 15.5 | 14.3 | [OSM](https://www.openstreetmap.org/?mlat=13.1153048&mlon=80.2233851#map=17/13.1153048/80.2233851) |
| H008 | Government Chengalpattu Medical College Hospital | 1 | 12.6758, 79.9796 | 48 | 35.6 | 37.9 | [OSM](https://www.openstreetmap.org/?mlat=12.6757833&mlon=79.9796443#map=17/12.6757833/79.9796443) |
| H009 | Government Sriperumbudur Taluk Hospital | 3 | 12.9567, 79.9449 | 40 | 2.3 | 1.7 | [OSM](https://www.openstreetmap.org/?mlat=12.9567121&mlon=79.9449356#map=17/12.9567121/79.9449356) |
| H010 | Government Kancheepuram District Headquarters Hospital | 2 | 12.8331, 79.7103 | 69 | 6.7 | 7.6 | [OSM](https://www.openstreetmap.org/?mlat=12.8331100&mlon=79.7102570#map=17/12.8331100/79.7102570) |
| H011 | Government Wallajabad Taluk Hospital | 3 | 12.7940, 79.8176 | 62 | 21.7 | 28.7 | [OSM](https://www.openstreetmap.org/?mlat=12.7939715&mlon=79.8175725#map=17/12.7939715/79.8175725) |
| H012 | Government Walajapet District Headquarters Hospital | 3 | 12.9247, 79.3576 | 107 | <0.1 (50 m, 2.1 s) | 0.1 | [OSM](https://www.openstreetmap.org/?mlat=12.9247470&mlon=79.3576004#map=17/12.9247470/79.3576004) |
| H013 | Government Vellore Medical College Hospital | 1 | 12.8441, 79.1367 | 107 | 32.7 | 37.0 | [OSM](https://www.openstreetmap.org/?mlat=12.8441327&mlon=79.1366903#map=17/12.8441327/79.1366903) |
| H014 | Government Ambur Taluk Hospital | 3 | 12.7867, 78.7169 | 107 | 73.1 | 78.1 | [OSM](https://www.openstreetmap.org/?mlat=12.7866600&mlon=78.7169070#map=17/12.7866600/78.7169070) |
| H015 | Government Gudiyatham Taluk Hospital | 3 | 12.9451, 78.8704 | 107 | 49.3 | 60.3 | [OSM](https://www.openstreetmap.org/?mlat=12.9451141&mlon=78.8703659#map=17/12.9451141/78.8703659) |

Designation evidence in `designations.csv` (`scheme=TAEI`):

| Hospital | Level | Order / evidence in CSV | `effective_on` | Confidence / caveat |
|---|---:|---|---|---|
| H001 | 1 | G.O.(Ms) 443 Annexure I Sl.1; TREval row 20 | 2020-11-02 | Supported by both sources |
| H002 | 1 | G.O.(Ms) 443 Annexure I Sl.2; TREval row 21 | 2020-11-02 | G.O. Annexure I row OCR partly garbled; name matched to TREval |
| H003 | 1 | G.O.(Ms) 443 Annexure I Sl.6 (wording conflict); TREval row 13 | 2020-11-02 | Wording conflict with Royapettah, flagged |
| H004 | 2 | G.O.(Ms) 443 Annexure II Sl.8; TREval rows 17 and 95 | 2020-11-02 | Duplicate Omandurar entries in TREval, flagged |
| H005 | 2 | G.O.(Ms) 443 Annexure II Sl.28; TREval row 18 | 2020-11-02 | Conflicts with Annexure I Sl.6 wording, flagged |
| H006 | 2 | G.O.(Ms) 443 Annexure II Sl.29; TREval row 23 | 2020-11-02 | Supported by both sources |
| H007 | 3 | TREval row 86 only | blank | G.O. level order not supplied; unverified draft |
| H008 | 1 | G.O.(Ms) 443 Annexure I Sl.11; TREval row 1 | 2020-11-02 | Supported by both sources |
| H009 | 3 | TREval row 79 only | blank | G.O. level order not supplied; unverified draft |
| H010 | 2 | G.O.(Ms) 443 Annexure II Sl.25; TREval row 46 | 2020-11-02 | Designation supported; coordinate identity unverified |
| H011 | 3 | TREval row 99 only | blank | G.O. level order not supplied; unverified draft |
| H012 | 3 | TREval row 50 only | blank | G.O. level order not supplied; unverified draft |
| H013 | 1 | G.O.(Ms) 443 Annexure I Sl.13; TREval row 10 | 2020-11-02 | Supported by both sources |
| H014 | 3 | TREval row 49 only | blank | G.O. level order not supplied; unverified draft |
| H015 | 3 | TREval row 109 only | blank | G.O. level order not supplied; unverified draft |

**Requirement check against provisional proxy:**

- ≥10 real hospitals on/well beyond both ends: **15 candidates** (7 Chennai/north end, 4 corridor interior, 4 Walajapet/Vellore/Ambur/Gudiyatham south/beyond end; H011 Wallajabad interior, H012 Walajapet endpoint). **Met** as candidate count; identities/coords still need human checking.
- ≥2 reachable Level 1 centres: **3 within 30 min** (H001 14.0, H002 16.6, H003 10.7). H008 (35.6 min) and H013 (32.7 min) are Level 1 but exceed the 30-min proxy threshold from their checked nearest points. **Met under proxy.**
- ≥3 reachable Level 2/3 centres: **8 within 30 min** — Level 2: H004 (14.3), H005 (15.8), H006 (12.4), H010 (6.7); Level 3: H007 (15.5), H009 (2.3), H011 (21.7), H012 (<0.1). **Met under proxy.**
- Shortfalls/limits: 30-minute cut-off is M1's provisional analysis proxy, not an approved rule; OSRM durations are modelling, not field times; H014 (73.1 min) and H015 (49.3 min) are beyond the 30-min proxy; geometry/official chainage mismatch (section 2) and candidate coordinate identity checks remain open.

## 4. Chronological designation history and conflicts

1. **G.O.(Ms) No.41 dated 05.02.2020** — TAEI HR/posts order for 39 centres and SPMU (9 MCH, 27 DHQH, 3 TK/taluk; Annexure I pp.6–9). Establishes TAEI centres/posts; does not assign TAEI trauma levels.
2. **G.O.(Ms) No.443 dated 02.11.2020** — second-year TNHSRP Rs.27,84,91,800; Annexure I pp.7–8 lists 13 Level-I institutions; Annexure II pp.9–10 lists 29 Level-II institutions. This is the primary level-designation source used for `designations.csv` where rows matched.
3. **G.O.(Ms) No.32 dated 27.01.2021** — amends G.O.443 budget line: Rs.10,00,000 civil modification moved from Pudukottai (Annexure II Sl.7) to Thiruvarur (Sl.6). No level changes.
4. **G.O.(Ms) No.410 dated 20.09.2021** — amends G.O.443 funding/HR: DMS Rs.24,00,000 of Rs.30,00,000 to TNMSC PD; para 5(x) Rs.2.60 crore DME training-centre funds; substituted HR Annexure/pay bands (neuro/anaesthesia/plastic/vascular/cardiothoracic surgeons, OT staff nurses, outsourcing OT technicians); revised DME budget heads; re-appropriation Rs.13,61,89,008. No institution level changes identified.
5. **G.O.(Ms) No.442 dated 11.10.2021** — referenced by G.O.55 as basis for Rs.1,50,000 to Pattukottai; **document absent**.
6. **G.O.(Ms) No.55 dated 21.02.2023** — Year 4 (2022–23) recurring operational cost Rs.15,83,34,880 (DME Rs.15,00,11,440; DMS Rs.83,23,440); Annexure II pp.7–8: RGGGH Rs.10,00,000, 37 institutions Rs.3,00,000, DHQH Erode/Kancheepuram/Cuddalore/Perambalur Rs.1,50,000, Pattukottai Rs.1,50,000 under G.O.442. Funding list, not a fresh level designation.
7. **TREval 2024–25 Final Report (received as `TREval-Report-220425.pdf`, PDF metadata 2025-04-25)** — Annexure 1 pp.46–50 lists 111 TAEI centres (13 Level I, 31 Level II, 67 Level III). Used as a cross-check and as unverified draft level source where no supplied G.O. level order was found; no `NK48` scheme column.

**Flagged conflicts / unresolved issues:**

- **Kilpauk vs Royapettah wording conflict:** G.O.443 Annexure I Sl.6 page image/OCR reads "Govt. Kilpauk Medical College Hospital & Royapettah"; Annexure II Sl.28 separately lists Govt. Royapettah Hospital at Level II. TREval lists Kilpauk (row 13) at Level I and Royapettah (row 18) at Level II. Draft resolves H003=Level 1 and H005=Level 2, but the wording conflict must be checked against an official copy.
- **Omandurar duplicate in TREval:** rows 17 and 95 both refer to Omandurar facilities (Govt Omandurar Medical College Hospital / Govt Omandurar Multispeciality Hospital), both Level II; G.O.443 Annexure II Sl.8 lists Govt Medical College & Hospital, Block B, Omandurar. Treated as one draft hospital H004; campus/block and possible duplicate identity require human verification.
- **Unverified Level III entries from TREval only:** H007, H009, H011, H012, H014, H015 have no supplied G.O. level order; `order_ref` says unverified and `effective_on` is blank. Do not present these levels as order-verified.
- **G.O.443 Annexure I OCR ambiguity:** rows 2–6 have partly garbled scanned text; names for H002, H003 (conflict), etc. need official-copy/page-image verification. Only rows cross-matched to TREval were used.
- **Candidate coordinate identity uncertainty:** H004 (OSM `Government Medical College`, Omandurar block/entrance unclear), H010 (OSM object labelled generic Government Hospital), H011 (OSM `Government hospital`; Overpass name:en only), H012 (hospital node plus nearby Government Head Quarters Hospital Blood Bank — identity inferred), and all other coordinates are map candidates only. No coordinate has `coords_checked=1`.
- **Missing `NK48` evidence:** no supplied order assigns `NK48` levels; `designations.csv` uses only `TAEI`. G.O.46 referenced by PRD is absent.
- **Geometry/chainage uncertainty:** 4.1% length mismatch, PIM anchor −713.9 m from uniform mapping, no official alignment geometry. Provisional approximation only.
- **No black-spot data:** no claims; field is NULL everywhere.

## 5. Files created / changed (and preservation checks)

**Changed (tracked):**

- `pipeline/ingest.py` — safe M1 ingest: `load_sources`, `load_hospitals`, `load_designations`, `upsert_sources`, `upsert_hospitals` (preserves human `coords_checked`/verified phone on re-ingest), `upsert_designations`, `ensure_rule_set` (draft only; never overwrites approved/retired rows), `name_similarity`, `match_hospitals`, `review_queue`, `main`.
- `pipeline/corridor.py` — corridor config loader/validator, GeoJSON LineString normaliser, UTM 44N interpolation, 1 km/paired directional demand-point builder/validator, idempotent corridor and demand-point upserts (stale unreferenced points deleted), optional `load_black_spots`/`snap_black_spots`, `main`.
- `config/corridor.yaml` — provisional `corridor-x` metadata for NH-48 Maduravoyal–Walajapet, km 13.8–107.091, F/R labels, geometry path.
- `tests/python/test_cli.py` — replaced the stale stub expectation (M1 stages must report not implemented) with a test that both M1 stages populate a temporary SQLite DB. All other CLI tests untouched.

**New (untracked):**

- `data/curated/hospitals.csv` (exact 13 columns, 15 draft rows).
- `data/curated/designations.csv` (exact 6 columns, 15 draft rows).
- `data/curated/corridor.geojson` (provisional LineString + documented metadata/assumptions).
- `data/raw/manifest.json` (8 source PDFs, checksums, pages, retrieval date, curated draft source, derived artifacts).
- `data/raw/trauma_orders/` — 6 unchanged source PDFs.
- `data/raw/nhai/` — 2 unchanged source PDFs.
- `data/raw/derived/treeval_2024_25_taei_inventory.csv` — 111-row Annexure 1 extraction.
- `data/raw/derived/m1_osrm_reachability.json` — 45 OSRM reachability checks.
- `tests/python/test_m1.py` — 7 M1 contract tests.
- `docs/m1_verification_report.md` — this report.

**Database (`data/out/golden.db`, pre-existing empty tables populated):** 9 `source` rows, 15 draft `hospital` rows, 15 draft `designation` rows, `corridor-x` row, 188 `demand_point` rows (all `black_spot` NULL), draft `rule_set 0.1-demo` row. CLI re-runs reported `rule_set=0.1-demo(updated)`, same counts.

**Not touched:** M2-owned `pipeline/routing.py`, `pipeline/gap.py`, `pipeline/pack.py`; `api/`; `web/`; existing `data/raw/osm/`; pre-existing modified `.gitignore`; pre-existing untracked `data/out/gaps/corridor-x/` and `data/out/packs/corridor-x/`; original PDFs in `Downloads`. No contract changes (`corridor-x` retained). No commit/push/stage was performed.

## 6. Verification and tests

- `.venv\Scripts\python -m pipeline ingest` → `sources=9 hospitals=15 designations=15 rule_set=0.1-demo(inserted)`; second run `rule_set=0.1-demo(updated)`, `possible_duplicate_pairs=0 review_queue=15`.
- `.venv\Scripts\python -m pipeline corridor` → `corridor-x`, `km=13.8-107.091`, `demand_points=188 (stored=188)`, `utm=EPSG:32644`, `no official black-spot dataset; black_spot=NULL`; second run same.
- `.venv\Scripts\python -m pytest -q` → **439 passed, 1 warning** (Starlette TestClient httpx deprecation warning), including 7 new `tests/python/test_m1.py` tests and updated CLI test. Tests cover exact CSV headers, draft flags, checksum/manifest consistency, idempotent upsert, preservation of human checks, approved-rule set preservation, name/distance duplicate matching/review reasons, bad-row rejection, UTM/chainage demand-point generation/IDs/upserts, optional black-spot snapping, and provisional pack gate exclusion (`load_hospitals(gated=True)` returns none for unchecked draft rows).
- `.venv\Scripts\ruff.exe check pipeline/ingest.py pipeline/corridor.py tests/python/test_m1.py tests/python/test_cli.py` → all checks passed.
- Verified raw PDF copies match originals byte-for-byte via SHA-256 in manifest; verified local OSRM 45/45 route queries succeeded; verified no official black-spot file exists → no snap claims.

## 7. Remaining M1 tasks / open limitations

- **Human coordinate verification (M1-02b):** inspect each of 15 hospitals on a map; resolve uncertain identities (especially H004, H010, H011, H012) and set `coords_checked=1` only after a person checks. Until then all hospitals are excluded from the M2 pack gate (`load_hospitals(gated=True)` returns none).
- **Phone verification:** blank/unverified phone fields remain blank/`0`; verify official numbers before setting phone/`phone_verified=1`.
- **Official source completion:** obtain and incorporate G.O.46, G.O.442, and official copies of G.O.443 pages for Annexure I rows 2–6; resolve Kilpauk/Royapettah wording and Omandurar duplicate/level status; verify TREval-only Level III rows against an order or keep explicitly unverified.
- **Corridor formalization:** decide whether to retain provisional `corridor-x` and provisional OSRM geometry for demo; obtain official NHAI alignment/chainage geometry to replace it or document acceptance of the 4.1% mismatch and anchor discrepancy; spot-check 5 demand points on a map (M1-04).
- **Black spots (M1-04b Tier B):** only if official MoRTH/NHAI data is obtained, place it at configured raw path/use optional `snap_black_spots`; otherwise keep no claims.
- **Clinical/rules gates:** clinician review of `config/rules.yaml` (still draft), OQ-4 distance threshold, OQ-6 injury rules, triage `triage.ts` review/vectors; fill `docs/clinical_review.md`; 20 scripted field cases in `tests/field/cases.csv` with expected colours; run the 20 cases through the app.
- **Field calibration:** time 8–10 road legs safely/lawfully as passenger into `tests/field/legs.csv`, then obtain approvals before changing `config/speeds.yaml` placeholders (currently both 1.0).
- **Reports/compliance:** one-page data-quality report (M1-09) and legal checklist LR-02..LR-05 (M1-11); final validation report with completeness/time error/affected km/median/worst gap; i18n/accessibility/Tamil text checks (M1-07b/M1-12, including clinical text marked draft and non-empty keys); re-run pack/demo rehearsal after human checks.
- **Repo hygiene:** pre-existing modified `.gitignore` and untracked generated `data/out/...` paths remain for the user/team to manage; do not blindly stage them.

## 8. Exact human actions (required before verified use)

1. **Map-check hospitals (blocking for `coords_checked=1`):** for each H001–H015, open the OSM map link in section 3 (or official hospital site) and confirm the exact facility, campus/block and usable entrance coordinate. Pay special attention to H004 Omandurar (Block B/campus), H010 Kancheepuram DHQH, H011 Wallajabad hospital identity, H012 Walajapet (confirm government DHQH vs nearby blood bank), H014 Ambur and H015 Gudiyatham. If wrong, update lat/lon in `data/curated/hospitals.csv`; only after human confirmation set `coords_checked=1`. Re-run `python -m pipeline ingest` (re-ingest preserves human checks).
2. **Verify phones:** call/check official hospital or Health Department numbers; put only verified numbers in `phone` with `phone_verified=1`; leave blank/0 otherwise.
3. **Resolve designation conflicts with official copies:** obtain G.O.(Ms) No.443 legible Annexure I/II pages, G.O.46 (Feb 2022), G.O.442 (11.10.2021) and any order underpinning TREval Level III facilities; confirm H003/H005 (Kilpauk/Royapettah wording), H004 Omandurar entries, and H007/H009/H011/H012/H014/H015 levels or keep explicitly unverified. Update `designations.csv` with exact order refs/effective dates and re-run ingest.
4. **Corridor decision:** obtain official NHAI alignment/chainage map if available; otherwise record acceptance of provisional OSRM-based geometry and the documented 93.291 km vs 97.113 km (~4.1%) mismatch plus PIM anchor −713.9 m difference. Spot-check 5 demand-point coordinates (including P0140/P0750/P1070 or similar) on a map. Confirm F/R labels with M2/team. Keep corridor id `corridor-x` unless doing a labelled contract-change PR.
5. **Clinical review:** engage a doctor/ER-trauma reviewer for 30 minutes; review `config/rules.yaml` (keep `status: draft` until approval), `packages/engine/src/triage.ts`, OQ-4 (20/25/30 km), OQ-6 (neck pain/casualties), destination rules; record reviewer name/decisions in `docs/clinical_review.md`; obtain sign-off before `approved_by`/`approved_on` are set.
6. **Field evidence:** create `tests/field/cases.csv` with 20 scripted cases and get doctor's expected colours; run them through app and record results. Safely/time 8–10 road legs as a passenger into `tests/field/legs.csv`; complete `tests/field/routing_check.csv`; use to calibrate speeds only after review.
7. **Legal/data-quality:** complete data-quality report and legal checklist LR-02..LR-05 in `docs/`; confirm no personal data in demo artifacts; confirm pack remains demo/synthetic/not approved until gates pass.
8. **Git/review:** review this report and `git status`; stage/commit only intended files (exclude pre-existing `.gitignore` change and unrelated untracked `data/out/gaps`/`packs` unless deliberate); open PR with the 9-part summary. Do not push or deploy without team review.
