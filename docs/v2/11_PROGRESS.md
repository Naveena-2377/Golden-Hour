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
