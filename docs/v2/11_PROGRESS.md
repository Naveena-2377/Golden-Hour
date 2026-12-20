# Golden Hour 2.0 — Progress log

Branch: `feature/member-2` (used for all v2 work by the project owner's decision, 2026-12-19).
Plans: `Golden_Hour_V2_Member_1_Plan_Delegated.md` (M1, implemented by coding agents) and `Golden_Hour_V2_Member_2_Backend_Plan.md` (M2). Both are in the owner's Downloads folder. They are not in this repository.

Entry format: task, status, commit, tests run, dependencies, blocker, next handoff.

## Stage 0 — contracts and baseline (plan M1-01)

| Task | Status | Commit | Tests | Notes |
|---|---|---|---|---|
| Ignore all `.env.*` except the template | Done | `c24a6b7` | n/a | `.gitignore` |
| Nine raw statewide sources in `data/statewide/raw/` with checksum manifest | Done | `77fb123` | `build_raw_manifest.py` checks each count and the 2,703-page total | NK-48 CSV has one duplicate `entity_code` (`H_21147`). PDF part 1 has a flate-stream warning. Both are recorded in the manifest. |
| `.gitattributes`: LF text, binary raw data | Done | `b3a4c13` | `git ls-files --eol` and manifest hash check | Stops CRLF rewrites from breaking raw hashes on Windows |
| Dataset schema and data contract | Done (self-approved; M2 review pending) | `1f33945` | schema check, 40 TPA flags match CSV exactly | `contracts/v2/dataset.schema.json`, `docs/v2/04_DATA_CONTRACT.md` |
| `.env.example` as the tracked v2 template | Done | `9cd90e2` | `.env` confirmed ignored | Keys empty. Model IDs filled from the research handoff, pending M1-05 verification. |
| Domain, voice, and REST contract drafts | Done (self-approved; M2 review pending) | `a60bcb8`, `28f8380` | `tests/contracts_v2` (17 tests) | `openapi.yaml`, `domain.schema.json`, `voice.schema.json`, `api.types.ts`, fixtures, negative cases |
| v1 Python baseline | Recorded | n/a | **449 passed, exit 0**, 63.7 s, Python 3.11.9, full dependency set | Runs in the local `.venv`. CI installs fewer packages (see CI row). |
| CI Python job: install real dependencies; remove the exit-5 exemption | Done | `3ba6551` | combined run: 466 passed locally | The old job installed four packages, so collection would fail. |
| `core_v2/interfaces.py`, typed errors, and mocks (routing, repository, assessment, referral, navigation, guidance, voice) | Done (self-approved) | `3d8ed42`, `a34a733`, `209a541` | `tests/core_v2` (29 tests), with `tests/contracts_v2` 46 passed | Mocks use synthetic fixtures only. Assessment rule is a MOCK RULE, not clinical. Mock routes report `engine: "mock"`. Mock voice requires `context.update` before proposals. Ruff clean. |
| Synthetic release A to H (dataset build) | Not started | — | — | Scenario fixtures A to H exist at contract level only. |
| v1 manifest and line-ending regeneration (M1-01) | Not started | — | — | Open. Existing manifests were not regenerated. |
| Node test baseline (engine, helper, dashboard) | Not run | — | — | Open. Needs `pnpm install`. |
| `v2/integration` base branch | Not created | — | — | Open. Development is on `feature/member-2`. |
| Voice protocol prose (`05_VOICE_PROTOCOL.md`) and this log | Done | `47a7ed4` | n/a | Self-approved; M2 review pending |
| Joint contract freeze with M2 | Pending | — | — | Needs M2 review of `contracts/v2/`. |

## Open items and decisions to revisit

- **Clinical and operational review.** None is assigned to this build (project owner decision, 2026-12-19). Everything clinical stays labelled as a prototype, and nothing claims clinical approval.
- **`IncidentState` has no synthetic or demo flag.** Decide before the joint freeze.
- **Voice output format** is unverified. Only `pcm_s16le` is in the enum.
- **Vocabularies** for observations and capabilities belong to M1-03 (`config/v2/`), not yet written.
- **v1 level collapse.** The v1 pipeline takes `MIN(level)` across schemes. The v2 data contract keeps each scheme's designation separate. The v1 behaviour stays only in v1.

## Status at end of the 2026-12-19 session

Prototype only. No clinical or operational reviewer exists for this build. Nothing here is clinical approval.

| Area | Status | Commits | Verified |
|---|---|---|---|
| M1-01 core_v2 protocols, errors, mocks | Done | 3d8ed42, a34a733, 209a541 | core tests in CI |
| M1-02 registry PDF extraction | Done (parser) | ea7f680 | 53,522 records, serials contiguous per part |
| M1-02 CSV normalisation | Done | 80b8135 | 2,569 canonical hospitals, 49 identity reviews |
| M1-02 statewide demo-001 release | Built, DEMO | a2a5fa1, 529ba44, 533d4b3 | JSON schema, FK, integrity, deterministic rebuild |
| M1-03 vocabularies and rule metadata | Draft | 01995d9, 9b08734 | validate_vocab OK, 24 tests |
| M1-04 referral engine on real data | NOT STARTED | — | — |
| M1-05 provider layer | Partly done | 4a9e3b5, 2644219 | Haiku model and Sarvam TTS live-checked; Sarvam STT not checked; no stateful conversation |
| M1-06 to M1-08 frontend | Done, see gaps | cb71283 … c743bb7, 4a929ee | 236 helper tests, build passes |
| M1-09 offline packs, statewide Gap Map | NOT STARTED | — | — |
| M1-10 integration and release | Partly done | — | backend integration tests |
| M2-01 backend foundation | Done | 6a713c3 (message covers DB commit too), f9f01ba | foundation tests |
| M2-02 SQLite and importer | Done | deb5bfa, af11ee8 | repository and importer tests |
| M2-03 REST endpoints | Done (mock services) | f9f01ba, 0ca716d | 57 contract tests |
| M2-04 voice WebSocket | Done (mock voice only) | 7ee5b5e | 19 tests, 5 repeated runs |
| M2-05 config, security | Done | d5d71d4, 3f50bb1 | 36 tests |
| M2-06 integration, CI, handover | Done | 374b2c0 … 63bd8b9 | API 194 passed, 1 skipped (symlink on Windows) |

Final checks at 63bd8b9: tests/python, contracts_v2, core_v2, config_v2 and data_v2 together 642 passed. Ruff on v2 paths clean. validate_vocab OK. Helper 236 passed and build passes (engine 276 and dashboard 8 at the Node baseline).

### Open items and known gaps

1. Frontend: pack-derived travel times show in grey as "estimate from pack". The design spec requires "ETA unavailable" unless a routing service returns the value. Decision pending owner confirmation (one-line change in components/EtaText.tsx).
2. Frontend: the landing hero image is removed from the app until the owner approves it. The asset is still in docs/v2/design/.
3. Frontend: real microphone, waveform motion, reduced-motion and Tamil layout were not verified in a browser (headless only). Tamil and Tanglish strings are unreviewed drafts.
4. Frontend: destination override and corrections are implemented as workflow state; the layers control is omitted.
5. Backend: real voice, OSRM routing, real assessment, referral, navigation and guidance services are not wired. Mock services only.
6. Backend: docs/OSRM_SETUP.md does not exist.
7. Backend: Dockerfile built (golden-hour-api:m2-06) and smoke-tested; docker compose up not run.
8. Data: redistribution terms UNKNOWN for all nine raw sources. Release referral_eligible_demo flag is not clinical approval.
9. Data: registry district is unreadable for 45% of records, so registry matches are a lower bound. Coordinates exist only for 743 NK-48 hospitals.
10. Vocabulary: only breathing_difficulty is marked critical; others need an owner decision. Registry type "unknown" vs "other" mapping needs reconciling in the importer.
11. Contracts: M2 joint approval of contracts/v2 is still PENDING.
12. Node 20 (CI) is unverified; the baseline ran on Node 24.22.3.


## Regression gate and performance baseline, 2026-12-20 (test gate passes; ruff step fails on other owners files)

Scope: CI workflow aligned with the current suites, new performance suite, and a regression run on the
working tree of feature/member-2. Nothing was committed by this run. Ruff findings below are in other engineers' files.

### CI changes (.github/workflows/ci.yml)

- python job sets SERVICE_MODE=mock and OSRM_URL=http://127.0.0.1:5000 at job level. No live keys or OSRM are needed.
- python tests run tests/python, contracts_v2, core_v2, api_v2, config_v2, integration and performance with `-m "not live"`.
- tests/integration is included, but the folder does not exist in this tree yet. The step fails with "file or directory not found" until it is committed.
- data job and the v2 data step use `-m "not live"` too. The Node jobs (engine, helper, dashboard) are unchanged.
- ruff job also covers tests/performance. tests/integration is not in the ruff paths yet.
- pyproject.toml registers the `live` marker. Existing live-style tests skip when their service is unreachable.

### Regression counts (exact)

| Suite | Command environment | Result |
|---|---|---|
| tests/python | SERVICE_MODE=mock, OSRM_URL=http://127.0.0.1:5000 | 549 passed, 0 failed |
| tests/api_v2 | default (conftest sets SERVICE_MODE=mock) | 313 passed, 1 skipped (symlink test, Windows) |
| tests/core_v2 + contracts_v2 + config_v2 + data_v2 | default | 249 passed |
| tests/performance | SERVICE_MODE=mock, OSRM_URL set | 5 passed |
| tests/integration | not present | not run |

Total in this gate: 1116 passed, 1 skipped, 0 failed.

### Performance baseline (release DB data/out/golden-v2.db, 50 requests, 3 warm-up)

| Check | p50 | p95 | Budget |
|---|---|---|---|
| POST /v2/hospitals/nearby, limit 20 | 40.3 ms | 50.9 ms | 300 ms (floor; 3x p95 = 153 ms) |
| GET /v2/hospitals/{id} | 27-28 ms | 32-35 ms | 300 ms (floor) |
| POST /v2/referrals/evaluate, fake routing, 10 runs | 215-241 ms | 303-311 ms | 910 ms (3x p95) |
| GET /v2/health, mock app | 13 ms | 14-25 ms | 100 ms |
| statewide pack tn-statewide 2026.12.1.json | n/a | 275,388 bytes | 500,000 bytes |

Notes: the golden DB has 2,569 hospitals and zero rows in v2_hospital_capability, so referral runs without capability matches.
The statewide pack is found under data/out/packs/tn-statewide and is not in git. The performance tests skip with a reason when the DB or pack is missing (CI).

### Failures by name and owner

None in the gate run.

### Ruff (ruff 0.17.7 in .venv)

`ruff check` on the v2 paths reports 18 errors, all in files outside the performance suite. 16 are auto-fixable:
- api/v2/dependencies.py, api/v2/models.py, api/v2/referral_engine.py, api/v2/router.py (I001 import order)
- api/v2/incidents.py (F401 unused CoreError; SIM102; SIM114)
- api/v2/referral_engine.py:116 (RUF007 zip vs pairwise)
- core_v2/providers/__init__.py (RUF022); core_v2/providers/voice.py (I001, F401)
- tests/api_v2/test_hospitals_overlay.py, test_referrals_engine.py, test_referrals_http.py (I001, F401), test_voice_live.py (I001)
- tests/core_v2/test_provider_live.py (I001)

This will fail the CI ruff step until those owners fix them. tests/performance is clean.

### Docker

docker 29.10.1 and compose v5.8.1 are present, and the daemon responds. `docker compose config -q` exits 0. No build was run.
