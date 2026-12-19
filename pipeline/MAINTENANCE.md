# M2 Maintenance, Records and Known Limitations (Task 23, M2 side)

This is the M2-owned maintenance index. Shared project docs under `docs/` and
`contracts/` are owned by the team and were not modified. Records below are
updated as M2 tasks complete; all synthetic fixtures are labelled and do not
represent real corridor/hospital data or measured travel times.

## Records index

| Required record | Location / status |
| --- | --- |
| Environment setup | `README.md` quick start (team/shared); local toolchain recorded in `pipeline/REPRODUCIBILITY.md` (CPython 3.11.9, SQLite 3.45.1, Node 24.22.3, pnpm 9.12.0, Vitest 1.6.1). |
| OSRM preparation | `pipeline/OSRM_SETUP.md` (Geofabrik Southern Zone extract, provenance, checksums, `osrm-extract`/`partition`/`customize`, `docker compose up -d osrm`). |
| Routing execution | `pipeline/routing.py` + `python -m pipeline route ...`; commands and metadata scheme in `pipeline/REPRODUCIBILITY.md`. |
| Pipeline command usage | `pipeline/cli.py` (`ingest`, `corridor`, `route`, `gaps`, `pack`, `whatif`); examples in `pipeline/REPRODUCIBILITY.md`. M1 stages are wired but require M1 modules/data. |
| Pack generation procedure | `pipeline/pack.py` `build`/`validate`/`publish`/`rollback`; CLI `python -m pipeline pack ... [--publish|--rollback]`; handoff details in `pipeline/M3_INTEGRATION_HANDOFF.md`. |
| Validation procedure | Python `pipeline.pack.validate`, pipeline tests, engine vectors/parity; commands in `pipeline/REPRODUCIBILITY.md`; real corridor field checks remain blocked. |
| Test results | Latest full Python suite: **433 passed, 1 warning** (pre-existing Starlette/httpx dependency deprecation); engine: **276 passed** in 8 files after the M4 handoff scenarios; `tsc --noEmit` clean (2026-12-18). |
| Performance measurements | `pipeline/PERFORMANCE.md` (synthetic offline benchmark, no network; <100 ms Python/desktop selection target met; Android device benchmark blocked on M4). |
| Routing validation records | `tests/field/routing_check.csv` contains 10 planned `NOT_RUN` cross-check slots — **not validated** against maps because real curated corridor geometry/field access and M1 data are unavailable. OSRM setup provenance is recorded in `pipeline/OSRM_SETUP.md`. |
| Engineering decision log | Frozen decisions A1–A13 summarised below; full narrative in local `M2 Context Notes.md` (not committed) and frozen contracts. |
| Known limitations / pending issues | Section below and `pipeline/REPRODUCIBILITY.md`. |
| Final artifact versions | Synthetic sample artifacts only (`contracts/fixtures/*`, generated synthetic DB/packs); real final pack version awaits M1 data and Task 21 freeze. No final non-synthetic version is claimed. |
| Integration handoff notes | `pipeline/M3_INTEGRATION_HANDOFF.md` (Task 19, M2 side) and `pipeline/M4_INTEGRATION_HANDOFF.md` (Task 20, M2 side). |

## Engineering decisions (A1–A13 summary)

1. Engine interfaces unchanged (frozen `contracts/api.types.ts`).
2. Snapping flags geometric direction ambiguity; M4 resolves/asks only when
   F/R suggestions differ; heading used only when reliable+moving.
3. Missing required h2h route is rejected by pack validation; runtime never
   fabricates a route.
4. Missing emergency/suitable baseline yields DB NULLs where schema allows;
   contract nullability clarifications remain pending `contract-change`.
5. Capability model is rules/designation plus negative exceptions; no positive
   availability inventory is invented.
6. Gate coords with `coords_checked=1` and source; unverified designation is
   labelled, never claimed as current availability.
7. Baseline gap analysis excludes temporary exceptions; runtime selection
   applies them.
8. Candidate pruning keeps 3 nearest per `(level, ownership)` group ordered
   `(base_seconds, metres, hospital_id)`; pruning comparison is reported.
9. Endpoint km accounting: F `[k,k+1]`, R `[k-1,k]`; lon-first geometry;
   partial km actual length; thresholds `>` for `km_over_*`, `>=` for stretches.
10. All-null summary median/worst remain `null` (flagged for `contract-change`);
    null gaps are never treated as zero.
11. M2 builds/validates and provides atomic publish/rollback helpers; M3 owns
    HTTP routes/auth/audit/serving.
12. Pack validation requires raw < 500,000 bytes and compressed < 500,000 bytes;
    manifest records exact raw size/SHA-256.
13. What-if uses stored matrices only; baseline fixed; scenario-only overlays;
    Red staged second legs; fixed stabilise scenarios; handover placeholder 0;
    multipliers on travel legs only.

## Regeneration triggers

Regenerate affected routing runs, gap outputs and packs (as a new immutable
pack version) whenever: hospital coordinates change; hospital designation
changes; corridor geometry changes; OSM dataset changes; routing configuration
changes; speed assumptions change; applicable rules change; or pack/gap
algorithm changes. Temporary exception updates use the existing exception
mechanism and runtime selection rather than forcing full routing recomputation.

## Known limitations and pending issues

- **M1 blockers:** real corridor geometry, hospital dataset/designations,
  versioned approved rules, road-leg observations and 10-point map checks are
  not yet available. Task 11 multipliers remain labelled placeholders `1.0`.
- **Field validation:** `tests/field/routing_check.csv` has no completed checks;
  do not claim routing was hand-verified against maps.
- **Contract/fixture issues for `contract-change`:** `Manifest` sample fixture
  hash/size mismatch (4564 / `eae3226c...`) vs actual `pack.sample.json`
  bytes; nullable gap fields (`GapProperties.emergency_id/emergency_min`,
  `GapSummary.median_gap_min/worst_gap_min`, what-if delta fields) need team
  clarification. Fixtures/contracts were not independently changed.
- **M3:** HTTP serving of M2 artifacts, auth/audit and integration checks are
  M3-owned and not yet wired in the skeleton.
- **M4:** helper UI/caching/offline service worker, Android low-cost device
  latency measurement and real pack load checks are M4-owned/blocked.
- **M1 stages:** `pipeline/ingest.py` and `pipeline/corridor.py` are wiring
  placeholders pending M1 modules/data; their CLI commands fail clearly until
  M1 delivers.
- **Sample data:** all fixtures are synthetic; OSRM car-profile durations are
  modelled baseline estimates, not ambulance measurements.
- **Observability:** JSONL logging is opt-in; no raw GPS/PII/secrets are logged;
  production log shipping/retention belongs to integration/deployment.

## Verification commands (M2)

```powershell
.venv\Scripts\python -m pytest tests\python -q
.venv\Scripts\python -m ruff check pipeline\_common.py pipeline\observability.py pipeline\routing.py pipeline\gap.py pipeline\pack.py pipeline\cli.py pipeline\select.py pipeline\whatif.py tests\python\test_m3_handoff.py tests\python\test_speed_assumptions.py
pnpm --filter engine test
pnpm --filter engine typecheck
.venv\Scripts\python -m tests.python.benchmark_pipeline --pretty
```
