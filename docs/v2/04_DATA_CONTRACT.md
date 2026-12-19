# Golden Hour 2.0 — Data contract: Tamil Nadu statewide hospital knowledge base

Status: APPROVED by the lead engineer on 2026-12-19 for M1 implementation. M2 review is pending and gates the SQLite adapter (section 5). This is a schema, not a populated dataset or proof of verified clinical services. Machine-readable contract: `contracts/v2/dataset.schema.json` (JSON Schema Draft 2020-12). Source checksums and counts: `data/statewide/raw/manifest.json`. Change rule: any field change bumps `schema_version` and updates this file and the schema in the same commit. One logical dataset, multiple normalized tables and derived export formats.

## 1. Exact raw input files

Done: the nine files are in `data/statewide/raw/` unchanged and are checked against `data/statewide/raw/manifest.json` (built by `scripts/v2/build_raw_manifest.py`). The three CSV headers and counts were checked directly; the six PDFs use the clinical-establishment registry table with data as of June 2025. Retain original bytes and SHA-256. Do not treat the registry's application date as the current operating date.

| Filename | Records/pages | Purpose |
|---|---:|---|
| `nk48-hospitals-2026-12-19.csv` | 773 records | NK-48 level, entity code, coordinates, district, TPA, timestamps |
| `speciality-wise-hospitals-2026-12-19.csv` | 1,835 records | Scheme identity, facility/ownership classifications, TPA and source metadata |
| `tpa-hospitals-2026-12-19.csv` | 2,168 records | Address, classification, grade and 40 specialty/procedure flags |
| `tamil page1 data_with date.pdf` | 350 pages | Clinical establishment registry |
| `tamil page2_with_date.pdf` | 367 pages | Clinical establishment registry |
| `tamil page3_with_date.pdf` | 694 pages | Clinical establishment registry |
| `tamil page4_with_date.pdf` | 1,027 pages | Clinical establishment registry |
| `tamil page5_with_date.pdf` | 150 pages | Clinical establishment registry |
| `tamil page6_with_date.pdf` | 115 pages | Clinical establishment registry |

Known data issue: `nk48-hospitals-2026-12-19.csv` has one duplicate `entity_code` (`H_21147`) on two rows. Handle it as an identity review (section 6, rule 2). Do not drop either row.

The research handoff Markdown is documentation, not a raw dataset input. Reuse the existing repository TAEI/government-order sources and OSRM graph if present. No new stock download is requested. The current uploads do not include a dedicated blood-centre directory; leave blood-centre records empty unless separately supported.

## 2. Global conventions

- One canonical ID per physical facility/branch. `hospital_id` is a stable string; do not make it a source row number or force shared entity codes to identify the same physical branch without checking. Preserve source identifiers separately. Use stable ID mapping across releases.
- Every property listed in the JSON Schema is required structurally; use `null` for unknown scalar values and empty arrays for no documented records. Empty arrays mean no records known, not confirmed absence. Capability status: documented / absent / unknown / conflicting. `absent` requires explicit evidence. Never map unlisted scheme flags to absence.
- Dates ISO 8601, timestamps UTC, local service schedules Asia/Kolkata; district names/codes normalized to current 38-district vocabulary; keep historical/raw spellings in source evidence. Missing/ambiguous district remains null pending review. Coordinates WGS84, `lat`/`lon`; India/Tamil Nadu plausibility and branch checks beyond JSON Schema range validation. GeoJSON export uses longitude first.
- All public contact values must be confirmed as institutional rather than personal. Keep raw registration mobile/email in restricted source files only; do not copy into public export, logs or evidence claim. `source_listed_institutional` does not mean the number has been called. `phone_verified` means a verification of the displayed emergency phone, not merely a verified registry entry.
- No blood stock, vacant beds, on-duty staff, outages, ambulance availability or patient acceptance in static release. `availability: []` is retained for compatibility; runtime operational readiness is unknown unless independently confirmed. `always_open` is a documented schedule, not proof of current readiness. Bed totals are source-reported capacity, not current vacancies.
- A scheme specialty listing is not equipment, on-call staffing or emergency readiness evidence. Preserve both raw flags and distinct capability evidence. A verified inspection status is not a live operational status. NK-48 level is not automatically TAEI level. Draft clinical rules remain demo-only; dataset alone cannot authorize destinations or transport.

## 3. Complete logical schema

All types below correspond to `contracts/v2/dataset.schema.json`. Lists of identifiers are unique within the array. Foreign keys, identity resolution, evidence completeness and semantic constraints are additional importer checks.

### Dataset release

| Field | Type / allowed values | Meaning / constraint |
|---|---|---|
| `schema_version` | '2.0.0' | See field name and global conventions. |
| `dataset_version` | string | See field name and global conventions. |
| `generated_at` | string (date-time) | See field name and global conventions. |
| `source_cutoff` | string or null (date) | See field name and global conventions. |
| `state` | 'Tamil Nadu' | See field name and global conventions. |
| `demo` | boolean | See field name and global conventions. |
| `synthetic` | boolean | See field name and global conventions. |
| `sources` | array of source | See field name and global conventions. |
| `evidence` | array of evidence | See field name and global conventions. |
| `capability_catalog` | array of capabilityDefinition | See field name and global conventions. |
| `hospitals` | array of hospital | See field name and global conventions. |
| `blood_centres` | array of bloodCentre | See field name and global conventions. |
| `identity_review` | array of identityReview | See field name and global conventions. |


### coordinates

| Field | Type / allowed values | Meaning / constraint |
|---|---|---|
| `lat` | number | Minimum -90. Maximum 90. |
| `lon` | number | Minimum -180. Maximum 180. |


### localizedText

| Field | Type / allowed values | Meaning / constraint |
|---|---|---|
| `en` | string | See field name and global conventions. |
| `ta` | string or null | See field name and global conventions. |


### fieldEvidence

| Field | Type / allowed values | Meaning / constraint |
|---|---|---|
| `field_path` | string | JSON Pointer relative to the containing record. |
| `evidence_ids` | array of string | See field name and global conventions. |
| `status` | documented / unknown / conflicting / human_verified / derived | See field name and global conventions. |


### source

| Field | Type / allowed values | Meaning / constraint |
|---|---|---|
| `source_id` | string | See field name and global conventions. |
| `source_name` | string | See field name and global conventions. |
| `filename` | string | See field name and global conventions. |
| `source_url` | string or null | See field name and global conventions. |
| `sha256` | string | Format validated by JSON Schema. |
| `source_data_date` | string or null (date) | See field name and global conventions. |
| `source_data_period` | string or null | Use e.g. 2025-06 when only month precision exists. |
| `retrieved_at` | string or null (date-time) | See field name and global conventions. |
| `access_terms` | string or null | See field name and global conventions. |
| `source_kind` | official_registry / scheme_directory / government_order / hospital_website / blood_centre_directory / osm / other | See field name and global conventions. |


### evidence

| Field | Type / allowed values | Meaning / constraint |
|---|---|---|
| `evidence_id` | string | See field name and global conventions. |
| `source_id` | string | See field name and global conventions. |
| `source_record_id` | string or null | See field name and global conventions. |
| `source_row_number` | integer or null | Minimum 0. |
| `source_page_number` | integer or null | See field name and global conventions. |
| `source_field` | string | See field name and global conventions. |
| `claim` | string | Sanitized factual claim; do not copy personal registration contacts. |
| `source_data_date` | string or null (date) | See field name and global conventions. |
| `retrieved_at` | string or null (date-time) | See field name and global conventions. |
| `verified_at` | string or null (date-time) | See field name and global conventions. |
| `verification` | documented / human_verified / conflicting / unverified | See field name and global conventions. |
| `notes` | string or null | See field name and global conventions. |


### externalId

| Field | Type / allowed values | Meaning / constraint |
|---|---|---|
| `namespace` | string | E.g. cmchis_entity_code, nk48_row_id, clinical_registry_part_row, hfr_id, osm_id. |
| `value` | string | See field name and global conventions. |
| `evidence_ids` | array of string | See field name and global conventions. |


### contact

| Field | Type / allowed values | Meaning / constraint |
|---|---|---|
| `contact_id` | string | See field name and global conventions. |
| `kind` | hospital_general / emergency_department / ambulance / blood_bank / reception / other_institutional | See field name and global conventions. |
| `channel` | phone / email / website | See field name and global conventions. |
| `value` | string | Public institutional contact only; phone stored as string. |
| `verification` | source_listed_institutional / human_verified | See field name and global conventions. |
| `verified_at` | string or null (date-time) | See field name and global conventions. |
| `evidence_ids` | array of string | See field name and global conventions. |


### interval

| Field | Type / allowed values | Meaning / constraint |
|---|---|---|
| `weekday` | integer | Minimum 1. Maximum 7. |
| `opens_at` | string | Format validated by JSON Schema. |
| `closes_at` | string | Format validated by JSON Schema. |
| `end_day_offset` | 0 / 1 | See field name and global conventions. |


### schedule

| Field | Type / allowed values | Meaning / constraint |
|---|---|---|
| `timezone` | 'Asia/Kolkata' | See field name and global conventions. |
| `always_open` | boolean or null | See field name and global conventions. |
| `weekly_hours` | array of interval | See field name and global conventions. |
| `evidence_ids` | array of string | See field name and global conventions. |
| `last_verified_at` | string or null (date-time) | See field name and global conventions. |


### capabilityDefinition

| Field | Type / allowed values | Meaning / constraint |
|---|---|---|
| `capability_code` | string | Format validated by JSON Schema. |
| `label` | string | See field name and global conventions. |
| `category` | emergency / specialty / equipment / infrastructure / blood_service / support_service | See field name and global conventions. |
| `unit` | string or null | See field name and global conventions. |
| `description` | string | See field name and global conventions. |


### capability

| Field | Type / allowed values | Meaning / constraint |
|---|---|---|
| `capability_code` | string | See field name and global conventions. |
| `status` | documented / absent / unknown / conflicting | See field name and global conventions. |
| `quantity` | integer or null | Minimum 0. |
| `schedule` | schedule or null | See field name and global conventions. |
| `coverage_type` | on_site / on_call / unknown / null | See field name and global conventions. |
| `evidence_ids` | array of string | See field name and global conventions. |
| `last_verified_at` | string or null (date-time) | See field name and global conventions. |


### schemeSpecialty

A scheme listing is not proof of facility equipment, on-duty staff or emergency availability; false means not listed in that source.

| Field | Type / allowed values | Meaning / constraint |
|---|---|---|
| `source_id` | string | See field name and global conventions. |
| `source_flag` | one of the 40 original TPA flag names (see section 4) | See field name and global conventions. |
| `listed` | boolean or null | See field name and global conventions. |
| `evidence_ids` | array of string | See field name and global conventions. |


### designation

| Field | Type / allowed values | Meaning / constraint |
|---|---|---|
| `scheme` | string | NK-48, TAEI, CMCHIS or another identified program. |
| `level` | integer or null | See field name and global conventions. |
| `status` | listed / not_listed / unknown / conflicting | See field name and global conventions. |
| `grade` | string or null | See field name and global conventions. |
| `tpa` | string or null | See field name and global conventions. |
| `directorate` | string or null | See field name and global conventions. |
| `edc_raw` | string or null | See field name and global conventions. |
| `edc_date_raw` | string or null | See field name and global conventions. |
| `source_year` | integer or null | Minimum 0. |
| `evidence_ids` | array of string | See field name and global conventions. |


### hospital

| Field | Type / allowed values | Meaning / constraint |
|---|---|---|
| `hospital_id` | string | Stable canonical facility ID; not a row number. |
| `name` | localizedText | See field name and global conventions. |
| `alternate_names` | array of string | See field name and global conventions. |
| `external_ids` | array of externalId | See field name and global conventions. |
| `state` | 'Tamil Nadu' | See field name and global conventions. |
| `district` | string or null | See field name and global conventions. |
| `district_code` | string or null | See field name and global conventions. |
| `taluk` | string or null | See field name and global conventions. |
| `city` | string or null | See field name and global conventions. |
| `locality` | string or null | See field name and global conventions. |
| `address` | string or null | See field name and global conventions. |
| `pincode` | string or null | Format validated by JSON Schema. |
| `coordinates` | coordinates or null | See field name and global conventions. |
| `entrance_coordinates` | coordinates or null | See field name and global conventions. |
| `coordinate_source` | string or null | See field name and global conventions. |
| `coordinates_verified` | boolean | See field name and global conventions. |
| `entrance_coordinates_verified` | boolean | See field name and global conventions. |
| `coordinate_accuracy_m` | number or null | See field name and global conventions. |
| `ownership` | gov / private / other / unknown | See field name and global conventions. |
| `facility_type` | hospital / medical_college_hospital / district_hospital / sub_district_hospital / phc / uphc / chc / nursing_home / maternity_home / specialty_hospital / clinic / diagnostic_centre / laboratory / other / unknown | See field name and global conventions. |
| `facility_type_raw` | string or null | See field name and global conventions. |
| `speciality_type` | single / multi / other / unknown | See field name and global conventions. |
| `system_of_medicine` | allopathic / ayush / mixed / other / unknown | See field name and global conventions. |
| `system_of_medicine_raw` | string or null | See field name and global conventions. |
| `registration_status` | verified / pending / rejected / unknown / conflicting | See field name and global conventions. |
| `registration_applied_date` | string or null (date) | See field name and global conventions. |
| `operational_status` | active / closed / unknown / conflicting | See field name and global conventions. |
| `contacts` | array of contact | See field name and global conventions. |
| `emergency_phone` | string or null | See field name and global conventions. |
| `phone_verified` | boolean | See field name and global conventions. |
| `total_beds` | integer or null | Minimum 0. |
| `icu_beds_total` | integer or null | Minimum 0. |
| `nicu_beds_total` | integer or null | Minimum 0. |
| `picu_beds_total` | integer or null | Minimum 0. |
| `operation_theatre_count` | integer or null | Minimum 0. |
| `hospital_schedule` | schedule or null | See field name and global conventions. |
| `capabilities` | array of capability | See field name and global conventions. |
| `scheme_specialties` | array of schemeSpecialty | See field name and global conventions. |
| `designations` | array of designation | See field name and global conventions. |
| `associated_blood_centre_ids` | array of string | See field name and global conventions. |
| `availability` | empty array only | Compatibility field for prior v2 wire contract. Static release intentionally contains no live availability. |
| `evidence_ids` | array of string | See field name and global conventions. |
| `field_evidence` | array of fieldEvidence | See field name and global conventions. |
| `identity_match_status` | resolved / review_required | See field name and global conventions. |
| `conflicting_fields` | array of string | See field name and global conventions. |
| `missing_fields` | array of string | See field name and global conventions. |
| `last_verified_at` | string or null (date-time) | See field name and global conventions. |
| `synthetic` | boolean | See field name and global conventions. |


### bloodCentre

| Field | Type / allowed values | Meaning / constraint |
|---|---|---|
| `blood_centre_id` | string | See field name and global conventions. |
| `name` | localizedText | See field name and global conventions. |
| `centre_type` | blood_bank / blood_storage_centre / other / unknown | See field name and global conventions. |
| `associated_hospital_id` | string or null | See field name and global conventions. |
| `district` | string or null | See field name and global conventions. |
| `address` | string or null | See field name and global conventions. |
| `coordinates` | coordinates or null | See field name and global conventions. |
| `coordinates_verified` | boolean | See field name and global conventions. |
| `contacts` | array of contact | See field name and global conventions. |
| `schedule` | schedule or null | See field name and global conventions. |
| `license_status` | documented_valid / documented_expired / unknown / conflicting | See field name and global conventions. |
| `license_number` | string or null | See field name and global conventions. |
| `license_expiry` | string or null (date) | See field name and global conventions. |
| `capabilities` | array of capability | See field name and global conventions. |
| `evidence_ids` | array of string | See field name and global conventions. |
| `field_evidence` | array of fieldEvidence | See field name and global conventions. |
| `last_verified_at` | string or null (date-time) | See field name and global conventions. |
| `synthetic` | boolean | See field name and global conventions. |


### identityReview

| Field | Type / allowed values | Meaning / constraint |
|---|---|---|
| `review_id` | string | See field name and global conventions. |
| `source_id` | string | See field name and global conventions. |
| `source_record_id` | string | See field name and global conventions. |
| `candidate_hospital_ids` | array of string | See field name and global conventions. |
| `reason` | string | See field name and global conventions. |
| `status` | pending / resolved / rejected | See field name and global conventions. |


## 4. Capability vocabulary and exact source mappings

Keep a versioned capability catalog. Suggested initial codes (populate only with evidence):

| Category | Canonical codes |
|---|---|
| Emergency | `emergency_department`, `trauma_care`, `resuscitation`, `emergency_surgery`, `ambulance_service`, `interhospital_transfer` |
| Equipment | `ct`, `mri`, `xray`, `ultrasound`, `ventilator`, `defibrillator`, `patient_monitor`, `ecg`, `dialysis_machine`, `cath_lab`, `ct_angiography`, `c_arm`, `oxygen_supply` |
| Infrastructure | `icu`, `nicu`, `picu`, `operating_theatre`, `emergency_ward`, `burns_unit`, `isolation_ward`, `laboratory`, `oxygen_infrastructure` |
| Blood service | `blood_bank`, `blood_storage`, `component_separation` |
| Specialty | All relevant normalized specialties from the registry and TPA source plus `anaesthesia`, `emergency_medicine`, `critical_care` |

Use `ct` and `mri` rather than creating duplicate `ct_scanner` / `mri_scanner` codes. Store aliases in importer mapping; freeze vocabulary with M2. `emergency_24x7` is represented as a documented emergency-department schedule (`always_open: true`), not a duplicate capability. `hospital_phone`, `blood_bank_phone`, `official_email`, and website are represented by typed institutional contacts; only the existing wire convenience `emergency_phone` and `phone_verified` are retained. An emergency contact must be consistent with the corresponding typed contact.

### All 40 exact TPA specialty/procedure columns

Preserve the original spelling and boolean/null in `scheme_specialties.source_flag` and `.listed`, even when multiple flags refer to related services. Keep the following values in the mapping, not as 40 unsupported capability booleans:

`bariatric_surgery`, `cardiology`, `cardiothoracic_surgeries`, `dermatology`, `ent`, `endocrinology`, `follow_up_procedure`, `gastroenterology`, `general_medicine`, `general_surgery`, `genitourinary_surgery`, `gynaecology_obstetric_surgery`, `haemotology`, `hepatology`, `infectious_diseases`, `interventional_cardiology`, `interventional_radiology`, `medical_oncology`, `neonatology`, `nephrology`, `neurology`, `neurosurgery`, `ofms`, `ophthalmology_surgeries`, `orthopedics`, `paediatric_intensive_care`, `paediatric_surgeries`, `paediatrics`, `plastic_surgery`, `pmr`, `psychiatry`, `pulmonology`, `radiation_oncology`, `rehabilitation`, `rheumatology`, `spine`, `surgical_gastro_enterology`, `surgical_oncology`, `vascular_surgeries`, `joint_replacement`.

Examples of proposed normalization aliases: `orthopedics` → `orthopaedics`; `gynaecology_obstetric_surgery` → `obstetrics_gynaecology_surgery`; `haemotology` → `haematology`; `ofms` → `oral_maxillofacial_surgery` (confirm abbreviation); `pmr` → `physical_medicine_rehabilitation` (confirm abbreviation); `genitourinary_surgery` remains distinct from a broader urology department; `follow_up_procedure` is a scheme procedure flag, not a medical specialty. Retain the raw code regardless of normalized label. No promotion to documented emergency capability without supporting evidence.

### Source-to-field mapping

| Source | Raw fields | Normalization |
|---|---|---|
| NK-48 CSV | id, s_no, entity_code, hospital_name, district, directorate, tpa, level, latitude, longitude, distance, created_on, updated_on | Preserve IDs, name, district and coordinate claim; parse `Level 1` etc. as NK-48-specific designation; archive distance/timestamps in raw evidence, not accident distance |
| Specialty-wise CSV | id, s_no, tpa, entity_code, hospital_name, district, subentities, single_multi, pvt_govt, directrate, edc, edc_date, year, created_on, updated_on | Resolve IDs; normalize facility classification and ownership; retain scheme metadata; do not interpret EDC without documentation |
| TPA CSV | s_no, tpa, entity_code, hospital_name, address, district, subentities, single_multi, pvt_govt, directrate, edc, edc_date, year, grade, 40 flags | Merge identity/address/classification; preserve source grade and specialty/procedure assertions, not quality or readiness rankings |
| Six clinical-establishment PDFs | S.No, Name of Clinical Establishment, Inspection details, Register Email, Address, Register Mobile, Sector, System of Medicine, System of Medicine(Specify), Type of Establishment, Specify Establishment, No of Beds, Applied Date | Extract page/row provenance, registration status, address, facility type, medicine system, reported specialty descriptions, reported total beds and applied date; keep registration contact details restricted, independently verify public contacts |
| Existing TAEI/orders | facility-specific designation and documented infrastructure where present | Preserve source-specific designation; no blanket inference of equipment or service readiness |
| Optional static enrichment | official hospital/blood-centre directories, verified institutional websites, OSM | Add evidence-backed coordinates, institutional contacts, documented services/hours, equipment and blood-centre links |

## 5. Physical SQLite storage (M2 adapter target)

The logical JSON document is a denormalized export. Use one normalized SQLite release database with the following tables. This extends the previously proposed `v2_hospital`/`v2_evidence` contract; M1 and M2 must approve the mapping before code changes. No independent source of truth in CSV and JSON.

| Table | Primary key | Foreign keys / essential fields |
|---|---|---|
| `v2_dataset_release` | dataset_version | schema_version, generated_at, source_cutoff, demo, synthetic |
| `v2_source` | source_id | filename, source URL/hash/date/terms |
| `v2_evidence` | evidence_id | source_id, page/row/field, claim, verification/date |
| `v2_hospital` | hospital_id | identity, classification, address, coordinates, verification, capacity and scalar fields |
| `v2_external_id` | hospital_id + namespace + value | hospital_id; source evidence links; don't globally assume namespace/value unique across branches |
| `v2_hospital_alias` | hospital_id + alias | hospital_id |
| `v2_contact` | contact_id | hospital_id OR blood_centre_id (exactly one owner), kind/channel/value/verification |
| `v2_capability` | capability_code | catalog label/category/unit/description |
| `v2_hospital_capability` | hospital_id + capability_code | hospital_id, capability_code, status, quantity, coverage_type, last_verified_at |
| `v2_scheme_specialty` | hospital_id + source_id + source_flag | hospital_id, source_id, listed (0/1/null); conflicts retained through evidence/review |
| `v2_designation` | designation_id | hospital_id, scheme, level, status, TPA/grade/source metadata |
| `v2_schedule` | schedule_id | service owner/capability or facility/centre; timezone, always_open, last_verified_at |
| `v2_schedule_interval` | schedule_id + weekday + opens_at + closes_at + end_day_offset | schedule_id; overnight interval semantics |
| `v2_blood_centre` | blood_centre_id | associated_hospital_id nullable, identity, location, licence |
| `v2_blood_centre_capability` | blood_centre_id + capability_code | centre and catalog FKs, status/quantity/schedule metadata |
| `v2_evidence_link` | evidence_id + subject_type + subject_id + field_path | evidence FK; typed target checked by importer; supports field-specific provenance |
| `v2_identity_review` | review_id | source_id, source_record_id, candidates/reason/status |
| `v2_hospital_spatial_key` | spatial_id INTEGER | unique hospital_id FK |
| `v2_hospital_spatial` | spatial_id INTEGER (R*Tree) | min_lat, max_lat, min_lon, max_lon; only usable coordinates |

Use SQLite foreign keys, CHECK constraints, parameterized queries and transaction-based import. Store one immutable DB per release or isolate all keys by dataset version if using a multi-release DB. Create indexes on district, facility type, hospital capability code/status, source IDs and contact kind. In the static dataset, omit a populated availability table (or keep an empty compatibility table); any later operational feed must be separately versioned and timestamped. R*Tree coordinates are derived from canonical verified/plausible locations; use exact filtering after spatial prefilter. Do not insert coordinates that are missing or demonstrably invalid.

## 6. ETL and validation acceptance criteria

1. Archive original sources; record checksum, actual data date or month precision, retrieval date and licensing/access notes. Extract PDFs using table/text methods first; retain part/page/row and verify multi-line columns. Quarantine failed extractions instead of guessing. Reconcile source row totals and account for every exclusion.
2. Merge exact entity codes only when facility identity is consistent. Check normalized name, district, address, pin code, branch and coordinates; do not merge on phone/name alone. Resolve repeated PDF serials using part/page/row; serials are not global IDs. Queue ambiguous matches.
3. Preserve clinics, labs and standalone diagnostic centres as distinct facility types if relevant to directory; keep excluded raw rows for audit. Do not promote all clinical establishments or rejected/pending registrations into eligible emergency hospitals. Separate directory inclusion from clinical eligibility.
4. Preserve conflicting source claims and identify the evidence used for a canonical field. Do not prefer newer retrieval dates over newer data-as-of dates. No fabricated values or implicit absent status. For positive/negative capability claims require evidence; for schedules, quantities and contact numbers require field-level evidence.
5. Validate JSON Schema using format checking, plus referential integrity (source IDs, evidence IDs, hospital IDs, catalog codes, blood centre IDs), uniqueness of physical identities and record keys, contact classification, dates, 38-district normalization, coordinate/entrance plausibility, schedule interval consistency and synthetic/demo isolation. Do not publish unresolved identity matches as eligible clinical referrals. Keep public exports free of personal registration contacts. Never infer current stock/availability from a source listing.
6. Report by district: source rows, canonical facilities by category, dedup/ambiguity, coordinate coverage, contact provenance, specialty evidence, capability unknownness, excluded and failed rows. Data completeness is not hospital quality. Build immutable release, hash outputs, verify database integrity and round-trip JSON equivalence; activate only on successful validation and preserve previous release.

## 7. Required output files

Generate under `data/statewide/releases/<dataset_version>/` from the same canonical records:

- `tamil_nadu_hospitals.db` — normalized SQLite database.
- `tamil_nadu_hospitals.json` — validated unified JSON export matching `dataset.schema.json`.
- `tamil_nadu_hospitals.csv` — flat analysis projection (one row per canonical hospital; array-valued fields serialized as JSON or documented count/summary, unknown left blank, no separate edits).
- `dataset.schema.json` — copy of `contracts/v2/dataset.schema.json` at release time.
- `manifest.json` — schema and dataset versions, UTC generation, actual source cutoff if known, counts, synthetic/demo flags, downloadable asset names, byte sizes and SHA-256 hashes.
- `data_quality_report.md` — coverage, missing fields, conflicts, unresolved matches, extraction failures and source limits.

Also emit previously agreed normalized JSONL release assets if the M2 importer expects them: `hospitals.jsonl`, `capabilities.json`, `hospital_capabilities.jsonl`, `availability.jsonl` (empty static stream), `evidence.jsonl`, `designations.jsonl`, `service_schedules.jsonl`, `hospitals.json.gz`. Include source/contact/identity-review/blood-centre normalized assets if needed to preserve all records. Finalize these row schemas and filenames in the joint contract before importing. Do not claim a validated release until data is actually extracted and tested.

## 8. Explicit limitations

As of approval on 2026-12-19: raw sources are registered with checksums and counts. No PDF text extraction, deduplication, contact verification or release build has run. JSON Schema verifies structure, not real-world accuracy. The SQLite mapping in section 5 is a design, not executed DDL. No clinical or operational reviewer is assigned to this build (project owner decision, 2026-12-19). Outputs stay labelled as a prototype, and nothing in this contract is clinical approval. Keep the engine in labelled demo mode.

## 9. Approval record

| Item | Value |
|---|---|
| Approved by | Lead engineer, self-approval after revision (project owner instruction, 2026-12-19) |
| Joint M2 approval | PENDING. Required before the SQLite adapter (section 5) is implemented. |
| Clinical and operational review | Not assigned for this build (project owner decision, 2026-12-19) |
| Machine-readable contract | `contracts/v2/dataset.schema.json` |
| Raw source manifest | `data/statewide/raw/manifest.json` |
