# Golden Hour v2 statewide hospital release statewide-001: data quality report

> Statewide release. No clinical or operational reviewer exists for this build. Not clinical approval. No live availability, bed vacancy, stock or on-duty staff is asserted.

- Dataset version: `statewide-001`; schema version `2.0.0`; generated_at `2026-12-19T00:00:00Z` (UTC).
- Source cutoff: not confirmed for the CSV exports (the manifest gives no data-as-of date). Registry data is as of 2025-06 per the printed source period. Retrieval date is not a data date.
- Build: scripts/v2/build_statewide_release.py, generated_at 2026-12-19T00:00:00Z. Dataset statewide-001 is a statewide release.

## 1. Summary counts

| Item | Count |
|---|---:|
| CSV source rows (NK-48 + speciality + TPA) | 4776 |
| CSV rows excluded (invalid entity_code) | 1 |
| CSV entity codes (valid, trimmed) | 2519 |
| Canonical CSV hospitals (JSON `hospitals`) | 2569 |
| Canonical hospitals with identity resolved | 2470 |
| Registry records extracted (6 parts) | 53522 |
| Registry records matched to a CSV hospital (claims only) | 183 |
| Registry records ambiguous (identity review, not merged) | 36 |
| Registry records unmatched (registry-only facility, DB) | 53303 |
| Hospitals carrying registry claims | 166 |
| Identity review entries pending (CSV / registry) | 49 / 36 |
| Hospitals flagged `referral_eligible_demo` | 155 |
| Phone-like numbers removed from address/claim text before export | 4 |
| Evidence rows in DB (all) / JSON (referenced) | 82491 / 29152 |

Unmatched registry records by reason: `blank_name` 9, `district_not_resolved` 24031, `no_comparable_name` 10, `no_csv_name_district_match` 29252, `pincode_conflict` 1.

Registry linkage rule: same normalized name (district words and `TN` removed), same district (from the address text against the 38 official names and registry-only spellings), and PIN agreement when both sides have one. Several compatible candidates, or a candidate still under identity review, go to identity review. No merge is made on registry data.

## 2. Coverage by district (38 official districts)

Source rows count raw CSV rows, including the excluded row. Registry counts use the district read from the address. Coordinates come only from NK-48 rows. Facility type comes only from source text.

| District | Source rows (NK-48 / speciality / TPA) | Canonical facilities | Coordinate coverage | Facility type known | Registry records matched | Hospitals with registry claims | Identity reviews (CSV / registry) | Registry-only facilities (DB) |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Ariyalur | 34 (5 / 13 / 16) | 19 | 5 (26.3%) | 15 (78.9%) | 6 | 4 | 1 / 0 | 194 |
| Chengalpattu | 174 (25 / 70 / 79) | 87 | 23 (26.4%) | 73 (83.9%) | 9 | 5 | 2 / 0 | 489 |
| Chennai | 365 (26 / 151 / 188) | 202 | 25 (12.4%) | 135 (66.8%) | 16 | 13 | 4 / 0 | 5748 |
| Coimbatore | 367 (74 / 148 / 145) | 195 | 72 (36.9%) | 133 (68.2%) | 13 | 13 | 1 / 7 | 2404 |
| Cuddalore | 124 (21 / 51 / 52) | 65 | 21 (32.3%) | 29 (44.6%) | 2 | 2 | 1 / 0 | 672 |
| Dharmapuri | 99 (16 / 39 / 44) | 56 | 15 (26.8%) | 39 (69.6%) | 6 | 5 | 1 / 4 | 505 |
| Dindigul | 124 (28 / 20 / 76) | 81 | 28 (34.6%) | 62 (76.5%) | 10 | 9 | 2 / 1 | 619 |
| Erode | 220 (47 / 86 / 87) | 110 | 47 (42.7%) | 64 (58.2%) | 8 | 8 | 1 / 2 | 903 |
| Kallakurichi | 78 (15 / 30 / 33) | 42 | 15 (35.7%) | 20 (47.6%) | 2 | 2 | 2 / 1 | 165 |
| Kancheepuram | 90 (16 / 31 / 43) | 47 | 15 (31.9%) | 33 (70.2%) | 0 | 0 | 2 / 1 | 1037 |
| Kanyakumari | 179 (18 / 80 / 81) | 88 | 18 (20.5%) | 60 (68.2%) | 8 | 8 | 1 / 2 | 758 |
| Karur | 93 (11 / 40 / 42) | 49 | 11 (22.4%) | 33 (67.3%) | 7 | 6 | 1 / 1 | 444 |
| Krishnagiri | 134 (25 / 53 / 56) | 79 | 25 (31.6%) | 40 (50.6%) | 3 | 3 | 1 / 4 | 635 |
| Madurai | 253 (24 / 108 / 121) | 138 | 24 (17.4%) | 90 (65.2%) | 21 | 19 | 1 / 2 | 1962 |
| Mayiladuthurai | 52 (11 / 20 / 21) | 28 | 11 (39.3%) | 17 (60.7%) | 0 | 0 | 2 / 1 | 218 |
| Nagapattinam | 33 (9 / 9 / 15) | 19 | 9 (47.4%) | 15 (78.9%) | 1 | 1 | 1 / 0 | 202 |
| Namakkal | 128 (19 / 50 / 59) | 64 | 16 (25.0%) | 54 (84.4%) | 7 | 7 | 2 / 0 | 531 |
| The Nilgiris | 39 (10 / 5 / 24) | 28 | 8 (28.6%) | 19 (67.9%) | 0 | 0 | 1 / 0 | 220 |
| Perambalur | 45 (8 / 17 / 20) | 22 | 8 (36.4%) | 19 (86.4%) | 2 | 2 | 0 / 0 | 141 |
| Pudukkottai | 82 (11 / 28 / 43) | 49 | 9 (18.4%) | 39 (79.6%) | 4 | 4 | 2 / 0 | 392 |
| Ramanathapuram | 84 (9 / 34 / 41) | 44 | 7 (15.9%) | 25 (56.8%) | 3 | 3 | 1 / 0 | 407 |
| Ranipet | 50 (9 / 18 / 23) | 25 | 9 (36.0%) | 13 (52.0%) | 1 | 1 | 0 / 0 | 145 |
| Salem | 267 (39 / 115 / 113) | 137 | 34 (24.8%) | 111 (81.0%) | 10 | 10 | 1 / 4 | 1452 |
| Sivaganga | 112 (21 / 41 / 50) | 61 | 21 (34.4%) | 34 (55.7%) | 2 | 2 | 0 / 1 | 318 |
| Tenkasi | 60 (11 / 23 / 26) | 35 | 11 (31.4%) | 14 (40.0%) | 3 | 2 | 1 / 0 | 253 |
| Thanjavur | 168 (35 / 64 / 69) | 87 | 35 (40.2%) | 64 (73.6%) | 2 | 2 | 0 / 0 | 814 |
| Theni | 82 (14 / 30 / 38) | 41 | 14 (34.1%) | 34 (82.9%) | 3 | 3 | 0 / 0 | 422 |
| Thoothukudi | 109 (22 / 42 / 45) | 58 | 21 (36.2%) | 28 (48.3%) | 9 | 8 | 0 / 1 | 541 |
| Tiruchirappalli | 210 (34 / 83 / 93) | 104 | 30 (28.8%) | 87 (83.7%) | 0 | 0 | 3 / 1 | 1285 |
| Tirunelveli | 111 (14 / 43 / 54) | 61 | 13 (21.3%) | 49 (80.3%) | 3 | 3 | 1 / 1 | 770 |
| Tirupathur | 39 (8 / 6 / 25) | 30 | 8 (26.7%) | 15 (50.0%) | 1 | 1 | 1 / 0 | 287 |
| Tiruppur | 162 (31 / 66 / 65) | 83 | 30 (36.1%) | 61 (73.5%) | 1 | 1 | 1 / 1 | 847 |
| Tiruvallur | 189 (31 / 71 / 87) | 99 | 31 (31.3%) | 74 (74.7%) | 2 | 2 | 2 / 0 | 764 |
| Tiruvannamalai | 104 (13 / 42 / 49) | 57 | 13 (22.8%) | 44 (77.2%) | 2 | 2 | 2 / 0 | 607 |
| Tiruvarur | 56 (19 / 10 / 27) | 33 | 19 (57.6%) | 16 (48.5%) | 0 | 0 | 0 / 0 | 349 |
| Vellore | 79 (14 / 31 / 34) | 42 | 13 (31.0%) | 30 (71.4%) | 7 | 7 | 5 / 0 | 745 |
| Villupuram | 65 (10 / 23 / 32) | 34 | 10 (29.4%) | 30 (88.2%) | 2 | 2 | 1 / 0 | 478 |
| Virudhunagar | 116 (20 / 44 / 52) | 70 | 19 (27.1%) | 47 (67.1%) | 7 | 6 | 1 / 1 | 577 |
| unresolved | 0 (0 / 0 / 0) | 0 | 0 (n/a) | 0 (n/a) | 0 | 0 | 0 / 0 | 24039 |

## 3. Missing-field rates by district

Percent of canonical CSV hospitals in the district with the field unknown or absent.

| District | Facilities | No coordinates | No address | No PIN | Ownership unknown | Speciality type unknown | Registration unknown |
|---|---:|---:|---:|---:|---:|---:|---:|
| Ariyalur | 19 | 73.7% | 15.8% | 68.4% | 0.0% | 52.6% | 78.9% |
| Chengalpattu | 87 | 73.6% | 9.2% | 62.1% | 0.0% | 25.3% | 94.3% |
| Chennai | 202 | 87.6% | 8.4% | 69.8% | 0.0% | 27.7% | 93.6% |
| Coimbatore | 195 | 63.1% | 26.2% | 80.5% | 0.0% | 37.4% | 93.3% |
| Cuddalore | 65 | 67.7% | 20.0% | 98.5% | 0.0% | 50.8% | 96.9% |
| Dharmapuri | 56 | 73.2% | 23.2% | 94.6% | 0.0% | 41.1% | 91.1% |
| Dindigul | 81 | 65.4% | 7.4% | 49.4% | 0.0% | 30.9% | 88.9% |
| Erode | 110 | 57.3% | 20.9% | 81.8% | 0.0% | 37.3% | 92.7% |
| Kallakurichi | 42 | 64.3% | 23.8% | 81.0% | 0.0% | 45.2% | 95.2% |
| Kancheepuram | 47 | 68.1% | 8.5% | 74.5% | 0.0% | 38.3% | 100.0% |
| Kanyakumari | 88 | 79.5% | 8.0% | 95.5% | 0.0% | 33.0% | 90.9% |
| Karur | 49 | 77.6% | 14.3% | 87.8% | 0.0% | 38.8% | 87.8% |
| Krishnagiri | 79 | 68.4% | 29.1% | 91.1% | 0.0% | 45.6% | 96.2% |
| Madurai | 138 | 82.6% | 13.0% | 92.8% | 0.0% | 33.3% | 86.2% |
| Mayiladuthurai | 28 | 60.7% | 25.0% | 85.7% | 0.0% | 60.7% | 100.0% |
| Nagapattinam | 19 | 52.6% | 21.1% | 84.2% | 0.0% | 52.6% | 94.7% |
| Namakkal | 64 | 75.0% | 7.8% | 87.5% | 0.0% | 39.1% | 89.1% |
| The Nilgiris | 28 | 71.4% | 14.3% | 92.9% | 0.0% | 32.1% | 100.0% |
| Perambalur | 22 | 63.6% | 9.1% | 77.3% | 0.0% | 36.4% | 90.9% |
| Pudukkottai | 49 | 81.6% | 12.2% | 65.3% | 0.0% | 46.9% | 91.8% |
| Ramanathapuram | 44 | 84.1% | 9.1% | 86.4% | 0.0% | 40.9% | 93.2% |
| Ranipet | 25 | 64.0% | 8.0% | 88.0% | 0.0% | 40.0% | 96.0% |
| Salem | 137 | 75.2% | 17.5% | 67.9% | 0.0% | 33.6% | 92.7% |
| Sivaganga | 61 | 65.6% | 18.0% | 73.8% | 0.0% | 39.3% | 96.7% |
| Tenkasi | 35 | 68.6% | 25.7% | 94.3% | 0.0% | 60.0% | 94.3% |
| Thanjavur | 87 | 59.8% | 21.8% | 95.4% | 0.0% | 39.1% | 97.7% |
| Theni | 41 | 65.9% | 7.3% | 70.7% | 0.0% | 48.8% | 92.7% |
| Thoothukudi | 58 | 63.8% | 22.4% | 82.8% | 0.0% | 56.9% | 86.2% |
| Tiruchirappalli | 104 | 71.2% | 10.6% | 67.3% | 0.0% | 27.9% | 100.0% |
| Tirunelveli | 61 | 78.7% | 11.5% | 91.8% | 0.0% | 41.0% | 95.1% |
| Tirupathur | 30 | 73.3% | 16.7% | 70.0% | 0.0% | 36.7% | 96.7% |
| Tiruppur | 83 | 63.9% | 22.9% | 81.9% | 0.0% | 45.8% | 98.8% |
| Tiruvallur | 99 | 68.7% | 12.1% | 54.5% | 0.0% | 38.4% | 98.0% |
| Tiruvannamalai | 57 | 77.2% | 14.0% | 82.5% | 0.0% | 56.1% | 96.5% |
| Tiruvarur | 33 | 42.4% | 21.2% | 81.8% | 0.0% | 48.5% | 100.0% |
| Vellore | 42 | 69.0% | 23.8% | 83.3% | 0.0% | 28.6% | 83.3% |
| Villupuram | 34 | 70.6% | 8.8% | 79.4% | 0.0% | 50.0% | 94.1% |
| Virudhunagar | 70 | 72.9% | 25.7% | 58.6% | 0.0% | 48.6% | 91.4% |
| unresolved | 0 | n/a | n/a | n/a | n/a | n/a | n/a |

Missing-field counts across all canonical hospitals (from `missing_fields`):

| Field | Hospitals missing |
|---|---:|
| address | 416 |
| capabilities | 2569 |
| city | 2569 |
| contacts | 2569 |
| coordinates | 1826 |
| district_code | 2569 |
| emergency_phone | 2569 |
| entrance_coordinates | 2569 |
| facility_type | 804 |
| hospital_schedule | 2569 |
| icu_beds_total | 2569 |
| locality | 2569 |
| nicu_beds_total | 2569 |
| operation_theatre_count | 2569 |
| operational_status | 2569 |
| picu_beds_total | 2569 |
| pincode | 2016 |
| registration_applied_date | 2416 |
| registration_status | 2403 |
| speciality_type | 1000 |
| system_of_medicine | 2403 |
| taluk | 2569 |
| total_beds | 2569 |

Always missing in statewide-001 (no source supports them): taluk, city, locality, district code, entrance coordinates, operational status, contacts, emergency phone, beds, ICU/NICU/PICU and operating theatre counts, schedules and capabilities.

## 4. Conflicts

| Conflicting field | Hospitals |
|---|---:|
| facility_type | 190 |
| registration_applied_date | 13 |
| registration_status | 5 |
| speciality_type | 677 |

Conflicts are kept, not resolved. Speciality flags are scheme listings, not capability evidence.

## 5. Extraction failures, exclusions and anomalies

- Registry extraction quarantine: 0 rows (serial continuity holds in every part).
- Registry records with a blank name: 9 (`part2-s03955`, `part2-s07571`, `part4-s00637`, `part6-s01023`, `part6-s01054`, `part6-s01490`, `part6-s01922`, `part6-s02610`, `part6-s03323`). Kept as unmatched facilities; not guessed.
- Registry values outside the expected vocabulary (likely PDF text-run errors, kept as printed). Type: `(blank)` x27, `wPMk` x1. Sector: `stmj` x1. System of medicine: `PMVZ` x1. Blank type of establishment on 27 records; these map to `unknown`.
- Registry names containing a standalone ` @ ` are kept as printed: 16 records.
- Registry PIN: 21728 records have a PIN. The printed `607 001` spacing is read by the release. The address field is the least certain registry field.
- Registry district unresolved from address: 24039 records (kept as `unresolved`; no district name, or several conflicting ones).
- Phone-like numbers removed from address text before export: 4 (a hospital landline inside a TPA address and a landline inside a registry address). The raw source files are unchanged.
- CSV coordinates rejected: 30 rows. By reason: `latitude:blank;longitude:blank` 7, `latitude:integer_only;longitude:integer_only` 1, `latitude:multiple_decimal_points;longitude:multiple_decimal_points` 1, `latitude:non_numeric;longitude:non_numeric` 1, `latitude:out_of_bounds` 5, `latitude:out_of_bounds;longitude:out_of_bounds` 6, `latitude:placeholder;longitude:placeholder` 1, `latitude:unrecognised_suffix;longitude:unrecognised_suffix` 1, `longitude:integer_only` 1, `longitude:out_of_bounds` 6.
- CSV coordinates accepted after cleanup (hemisphere/trailing artefact): 15.
- Excluded CSV rows (kept for audit in the source files, absent from hospitals):
- source `cmchis_speciality_csv` row 415: entity_code_raw `-`, reason `invalid_entity_code`

## 6. Known limitations

1. No clinical or operational reviewer. Nothing here is clinical approval, and `referral_eligible_demo` is a directory flag for the demo engine only.
2. No live operational data: no bed vacancy, blood stock, on-duty staff, outages or acceptance. `availability` is empty by contract. Bed totals are not in the sources.
3. Identity merges rest on entity code plus normalized name plus district (CSV) and name plus district plus PIN (registry). No address check is possible for most CSV rows, so branch identity is not confirmed.
4. Coordinates exist only for NK-48 rows and are not independently verified. The 743 accepted are source claims; `coordinates_verified` is false throughout.
5. Registry district could not be read for 24039 of 53522 records, so they cannot be matched to a CSV hospital. Registry match counts are a lower bound and vary by district.
6. Registry extraction is from PDF text. Row boundaries can be off by one line, so addresses can be wrong. Some type/system/sector values are PDF artefacts (kept as printed).
7. Scheme specialty flags are listings from two schemes. False means not listed in that source, not absence of service.
8. Source redistribution terms are `UNKNOWN` in the raw manifest for every file. The release does not assert any licence.
9. Registry-only facilities (clinics, labs, diagnostic centres and unmatched hospitals) are only in the SQLite release, because the JSON schema has no place for them. They are never referral targets.
10. No blood centres, schedules or capability evidence were available; those tables are empty by design.
