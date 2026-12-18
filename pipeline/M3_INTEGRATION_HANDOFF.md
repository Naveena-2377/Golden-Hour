# M2 to M3 Integration Handoff (Task 19, M2 side)

This note lists the M2-owned artifacts and functions M3 can serve, with their
version associations, failure conditions and synthetic verification coverage.
All sample data is **synthetic** and OSRM estimates are modelled road-network
baseline estimates, not measured travel times or verified availability.
M1's curated real corridor/hospital dataset and approved rules are still
required before a production/demo release can be presented as real.

## Deliverables and entry points

| M2 deliverable | Where | What M3 consumes |
| --- | --- | --- |
| Routing run record | `run` row written by `pipeline.routing.run_routing()` | `id`, `corridor_id`, `started_at`, `osm_date`, `engine`, `speed_day`, `speed_night`, `stabilise_min`, `rules_version`, JSON `notes` (safe metadata counts/warnings/engine version/duration). |
| Complete travel matrix | `travel` rows | `(from_id, hospital_id, seconds, metres, run_id)`. Unreachable pairs are omitted and listed in run notes; never stored as zero. |
| Hospital-to-hospital matrix | `hospital_travel` rows | `(from_hospital, to_hospital, seconds, metres, run_id)`. Unreachable pairs are omitted and listed in run notes. |
| Gap-result records | `gap_result` rows written by `pipeline.gap.compute_gaps()` | Linked by `run_id`, `corridor_id`, `category`, `period`; includes emergency/suitable ids/seconds, gap minutes, direct/staged Red seconds. |
| GapCollection GeoJSON | `compute_gaps(..., write_file=True)` at `data/out/gaps/{corridor}/{category}_{period}.geojson` (or `output_dir`) | Contract `GapCollection` JSON returned by function and written atomically; `FeatureCollection`, `summary`, `meta` (`run_id`, `pack_version`, `rules_version`, `osm_date`, `synthetic`, `assumptions`), `features`. |
| Stretch detection | `pipeline.gap.stretches(collection_or_path, min_gap)` | List of contract `Stretch` objects (`dir`, `km_from`, `km_to`, `length_km`, `max_gap_min`, `mean_gap_min`). Qualifies `gap_min >= min_gap`; contiguous per direction only; sorted by max gap descending. |
| Validated pack | `pipeline.pack.build(...)` return fields `pack`, `pack_path`, `manifest`, `manifest_path`, `sha256`, `size_bytes`, `compressed_size_bytes`, `pruning` | Pack JSON contract + immutable version record. Raw < 500,000 bytes and gzip < 500,000 bytes; every candidate/h2h route validated. |
| Manifest | `data/out/packs/{corridor}/manifest.json` (+ `build` return `manifest`) | Contract `Manifest`: `pack_id`, `version`, `sha256`, `size_bytes`, `built_at`, `demo`, `rules_version`, `pack_url` (`/v1/packs/{corridor}/{version}`). SHA-256/size match exact served pack bytes. |
| Pack-release information | `pack_release` rows managed by `build`, `publish`, `rollback` | `corridor_id`, `version`, `sha256`, `size_bytes`, `demo`, `rules_version`, `run_id`, `built_at`, `file_path`, `is_current`, `published_at`. Versions are immutable; one current release per corridor. |
| What-if helper | `pipeline.whatif.run_whatif(request, *, conn=...) -> dict` | Contract `WhatIfResponse`: `base`, `scenario`, `delta` (`km_improved`, `median_gap_delta_min`, `worst_gap_delta_min`, `total_minutes_saved`), optional `geojson`. Uses stored tables only; writes no DB/file rows and calls no OSRM. |
| Validated pack / manifest / release APIs | `pipeline.pack.validate(...)`, `publish(corridor_id, version, ...)`, `rollback(corridor_id, to_version, ...)` | M3 owns HTTP routes/auth/audit; calls these helpers or shares the same validation rules before changing `is_current`. |

## Required version associations

- `travel.run_id` and `hospital_travel.run_id` point to the routing `run.id`.
- `gap_result.run_id` points to the same routing run; GeoJSON `meta.run_id`,
  `meta.pack_version`, `meta.rules_version` and `meta.osm_date` match the run
  and referenced pack version.
- `pack_release.run_id` links the pack to its routing run; `rules_version`
  and `demo` match the pack/manifest; manifest `sha256`/`size_bytes` match the
  exact pack file bytes.
- `whatif` compares baseline and scenario against the same routing run and
  stored matrices only.

## Documented failure conditions

- CLI/pipeline domain errors are typed in `pipeline._common`:
  `ConfigError`, `DataError`, `RoutingError`, `RoutingValidationError`,
  `GapError`, `PackError`, `PackValidationError`, `PackVersionError`,
  `WhatIfError` (all subclass `PipelineError`), plus `SelectionInputError` in
  selection.
- Routing request/response failure aborts before writing any run/travel rows;
  duplicate `run_id` is rejected; invalid matrix cells/unreachable values are
  not silently coerced to zero.
- Gap analysis rejects invalid/non-complete runs, malformed matrices, negative
  computed gaps and missing rule/pack versions. Null gaps remain `null` (and
  all-null summary median/worst remain `null` per frozen resolution A10;
  contract nullability change is still flagged for `contract-change`).
- `build` refuses existing versions, non-approved rules for non-demo packs,
  missing checked hospitals/sources/routes, oversized packs, duplicate IDs and
  schema/hash mismatches before exposing a release. Failed writes clean up
  temporary files and do not leave a partial manifest/current pointer.
- `publish` refuses non-demo packs while rules are draft, missing/corrupted
  artifacts, and hash/size mismatches; previous `is_current` release and
  manifest remain in place. `rollback` validates the target artifact before
  switching and restores its manifest atomically.
- `whatif` rejects malformed requests/changes, missing corridor/run or
  conflicting operations with `WhatIfError`; it never writes scenario changes
  back to the database.
- Optional JSONL observability (`--log-file` / `PIPELINE_LOG_FILE`) records
  safe metadata only and separates warnings from fatal failures; raw GPS
  coordinates, PII and secrets are never logged.

## M2-side verification (synthetic only)

- `tests/python/test_m3_handoff.py` exercises the synthetic end-to-end chain:
  run-linked gap records + GeoJSON, stretches, pack build/validate/manifest
  hash, publish/rollback, release associations, what-if read-only behavior,
  and draft-rule/corrupted-artifact refusal.
- Existing focused suites: `tests/python/test_routing.py`,
  `test_gap.py`, `test_pack.py`, `test_whatif.py`, `test_cli.py`,
  `test_observability.py`, `test_speed_assumptions.py`.
- Full Python suite and engine tests passed at Task 11 commit `aaba5e0`;
  see `pipeline/REPRODUCIBILITY.md` for environment and commands.

## Still owned by M3 / blocked on M1

- HTTP routes (`/v1/packs/...`, `/v1/exceptions/...`, `/v1/gaps`,
  `/v1/gaps/stretches`, `/v1/whatif`, admin publish/rollback), auth, audit,
  `GAPS_PUBLIC` switch and real API contract tests are M3-owned.
- Real M1 corridor/hospital/designation data and approved rules are required
  before final non-synthetic pack, gap artifacts and release rehearsal.
- The known sample manifest fixture hash/size mismatch remains a shared
  fixture issue for the team `contract-change` process; generated packs from
  `build` are internally consistent.
