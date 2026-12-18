# M2 Reproducibility and Maintainability Record (Task 17)

This record captures how the M2 routing, gap, offline pack and what-if artifacts
are traced to source data, rules, speed assumptions, routing engine version and
code revision.  It also records the maintainability review and verification
commands run for Task 17.  Nothing here claims that modelled OSRM car-profile
times are measured ambulance travel times, and no real M1 corridor/hospital data
is assumed.

## Code revision and environment

- Branch: `feature/member-2`.
- Revision recorded before the Task 17 cleanup/docs commit:
  `4f079f7c8611d84461a8a4d242196bd59a99b6c1` (Task 16).  Task 17 itself changes
  code quality, tests and documentation only; rerun the verification commands
  below and record the resulting commit when publishing artifacts.
- Python: CPython 3.11.9 in `.venv`, SQLite 3.45.1.
- TypeScript/Node: Node 24.22.3, pnpm 9.12.0, Vitest 1.6.1; TypeScript checked
  with `tsc --noEmit`.
- Windows 10 host; performance numbers are host-dependent synthetic
  measurements and are recorded separately in `pipeline/PERFORMANCE.md`.

## Source dataset and routing engine provenance

The OSM extract and provenance sidecar are intentionally git-ignored under
`data/raw/osm/`; the values below are copied from
`data/raw/osm/provenance.json` and `pipeline/OSRM_SETUP.md` so they remain
auditable without committing the large extract.

| Item | Recorded value |
| --- | --- |
| Local file | `data/raw/osm/tamil-nadu.osm.pbf` (Geofabrik Southern Zone extract covering Tamil Nadu and neighbouring states; not Tamil Nadu only) |
| Source URL | `https://download.geofabrik.de/asia/india/southern-zone-latest.osm.pbf` |
| Source page | `https://download.geofabrik.de/asia/india/southern-zone.html` |
| Dataset snapshot date | `2026-12-16` |
| HTTP `Last-Modified` | `Thu, 17 Dec 2026 00:04:22 GMT` |
| Downloaded at (UTC) | `2026-12-17T14:49:27Z` |
| Size | `561801717` bytes |
| MD5 (from source `.md5`) | `eca84695608771b0b62e9c29325cc607` |
| SHA-256 | `ea32dbd035d3ac309223977f4ed2f6e660bd97657d13c087ce6375840df62ef8` |
| OSRM image | `osrm/osrm-backend:latest` |
| Recorded backend version | `v5.26.0` |
| Profile / algorithm | `/opt/car.lua`, MLD |
| Preprocess | `osrm-extract -p /opt/car.lua /data/tamil-nadu.osm.pbf`, then `osrm-partition` and `osrm-customize` on `/data/tamil-nadu.osrm` |
| Container | `golden-hour-osrm-1` (`docker compose up -d osrm`) |
| License | OpenStreetMap contributors, ODbL 1.0 |

This dataset confirms local OSRM setup only; real corridor coverage and
hospital checksum validation still require M1 data.

## Rules, speed configuration and run association

- Rules version `0.1-demo` is the current draft rule set in
  `config/rules.yaml` / the sample database.  Draft rules allow demo packs only;
  non-demo pack publication is refused until a reviewer approves the rule set.
- Current speed values in `config/speeds.yaml` are explicitly **placeholder
  assumptions**, not calibration: `day: 1.0`, `night: 1.0`,
  `night_from: "20:00"`, `night_to: "06:00"`,
  `stabilise_scenarios_min: [30, 120]`, `handover_min: 0`.  Calibration needs
  M1 road-leg observations and is blocked; see
  `pipeline/SPEED_ASSUMPTIONS.md` for where the multipliers apply, parity
  coverage and the pending recalibration procedure.
- Routing runs store `run.id`, `corridor_id`, `started_at`, `osm_date`,
  `engine`, `rules_version`, `speed_day`, `speed_night`, `stabilise_min` and
  JSON `notes`.  Notes include `engine_version` (taken from CLI
  `--engine-version` or `OSRM_VERSION`, otherwise `"unspecified"`),
  `profile`, `duration_ms`, `validation_failures`, request/batch counts and
  unreachable-pair warnings.  The pipeline does not issue an extra `/version`
  HTTP request during routing.
- `travel` and `hospital_travel` rows link to their originating `run_id`;
  `gap_result` rows link to the same `run_id`; `pack_release` rows link
  `corridor_id`, `version`, `run_id`, `rules_version`, `built_at`, `sha256`,
  `size_bytes`, `demo` and `is_current`.  The pack JSON also embeds `version`,
  `built_at`, `rules_version`, `osm_date`, `corridor` and `speed`.
- Generated artifact versions are immutable identifiers: a new build chooses a
  new version, existing pack files/manifests are not overwritten, and manifest
  replacement is atomic.  Publishing/rollback update only the current pointer
  and manifest for an already validated artifact; corrupted artifacts are
  rejected while the previous valid release stays current.
- `clock`/timestamps use ISO 8601 UTC (`iso_utc`/`--built-at`/`--now` where
  exposed).  Routing/gap/pack CLI commands can append privacy-safe JSONL command
  records with `--log-file` or `PIPELINE_LOG_FILE`; these never contain raw GPS
  coordinates, PII or secrets and separate warnings from fatal failures.

## Reproduction commands

```powershell
# Full Python suite (isolated temporary DBs; no production data writes).
.venv\Scripts\python -m pytest tests\python -q

# Focused M2 checks.
.venv\Scripts\python -m pytest tests\python\test_routing.py tests\python\test_gap.py tests\python\test_pack.py tests\python\test_cli.py tests\python\test_whatif.py tests\python\test_observability.py -q
.venv\Scripts\python -m pytest tests\python\test_performance.py tests\python\test_properties_integration.py -q

# Static checks (M2 files clean; see review note below).
.venv\Scripts\python -m ruff check pipeline tests\python packages

# Engine checks and offline timing checks.
pnpm --filter engine test
pnpm --filter engine typecheck

# Synthetic benchmark (no network; writes only temporary files).
.venv\Scripts\python -m tests.python.benchmark_pipeline --pretty
```

Typical pipeline invocation (all paths supplied explicitly; use temporary or
explicit database/output paths for isolated runs):

```powershell
.venv\Scripts\python -m pipeline route --db <db> --corridor <id> --run-id <run-id> --osm-date <YYYY-MM-DD> --engine-version <version>
.venv\Scripts\python -m pipeline gaps --db <db> --corridor <id> --run-id <run-id> --pack-version <version> --category red --period day --output-dir <dir>
.venv\Scripts\python -m pipeline pack --db <db> --corridor <id> --version <version> [--publish] --output-dir <dir>
.venv\Scripts\python -m pipeline whatif --db <db> --request <request.json>
```

The OSRM extract preprocessing commands and Docker details are in
`pipeline/OSRM_SETUP.md`.  M1 ingestion/corridor commands are owned by M1 and
require its real dataset.

## Recorded verification (2026-12-18)

- `.venv\Scripts\python -m pytest tests\python -q` -> **433 passed, 1 warning**
  after the Task 19 M2-side handoff tests (431 passed at the Task 17 commit;
  the warning is the pre-existing FastAPI/Starlette deprecation emitted by a
  third-party dependency; no failing tests).
- `pnpm --filter engine test` -> **8 files / 276 tests passed** after the
  Task 20 M4-side handoff scenarios (270 tests / 7 files before).
- `pnpm --filter engine typecheck` -> exit 0.
- `.venv\Scripts\python -m ruff check pipeline tests\python packages` -> only
  one pre-existing import-order finding remains at `tests/python/test_health.py`
  (M3-owned API health test, not modified by M2).  M2 Python files are clean.

The benchmark and exact synthetic digests/counts are in
`pipeline/PERFORMANCE.md`; rerunning the same seeded workload reproduces those
digests.  M1 real corridor/hospital data, approved clinical rules, road-leg
observations and M4 low-cost-phone latency benchmarking remain external
dependencies.

## Task 17 code-quality review and cleanup

Reviewed M2 Python modules for naming, focus, pure-vs-I/O separation, type
hints, docstrings, magic values, duplicated logic and exception handling:

- Centralised incomplete/malformed routing-run notes checking in
  `pipeline/_common.py` (`ensure_run_complete`) instead of duplicating slightly
  different implementations in `gap.py` and `pack.py`.  Incomplete runs, and
  notes that look like JSON but do not parse, now produce an actionable error
  instead of being silently treated as complete.  Non-JSON/absent notes remain
  compatible with the schema's free-text notes column.
- Removed duplicated helper code from `gap.py` and `pack.py`, preserving
  `GapError`/`PackError` wrapping for callers and existing contract return
  shapes.
- Standardised `resolve_run()` docstring and ensured all callers (gap, pack,
  what-if) reject incomplete runs through the shared helper before producing
  dependent output.
- Cleaned `tests/python/test_select_vectors.py` to use safe file context
  managers and clear names without changing vector assertions, and added a
  regression test for malformed run notes.
- Kept modules separated: `observability.py` owns privacy-safe event building
  and redaction; `routing.py` owns network/DB routing; `gap.py` owns planning
  metrics/GeoJSON; `pack.py` owns immutable artifact validation/publication;
  `whatif.py` owns scenario-only overlays; `select.py` and TypeScript engine
  modules remain pure and I/O-free.  No new dependencies were added.
- Deliberate non-changes: no contract/schema/rule/speed calibration changes,
  no server config changes, no extra indexes or caches, and no broad silent
  exception handlers were introduced.  Atomic-write cleanup remains best-effort
  only after the original failure has already been raised/replaced.

### Known limitations and pending contract issues

- The sample manifest fixture's recorded `size_bytes`/`sha256` do not match the
  current `pack.sample.json` bytes; this is a pre-existing fixture issue for the
  team contract-change process and was not modified.
- Some fixture/type nullability mismatches (for example nullable emergency/summary
  values typed as non-null in frozen contracts) remain documented team
  ambiguities; no independent contract edits were made.
- `M1` corridor/hospital data, approved rules, road-leg observations, real field
  validation, M3 API integration and M4 device benchmarking are required before
  claiming production/demo finalization.

## Regeneration triggers

Regenerate affected routing runs, gap outputs and packs (as a new immutable pack
version) when hospital coordinates or designations change, corridor geometry or
demand points change, the OSM extract changes, routing configuration changes,
speed assumptions change, rules change, or pack/gap algorithms change.  Temporary
capability exception updates use the existing exception mechanism and runtime
selection rather than forcing full routing recomputation.
