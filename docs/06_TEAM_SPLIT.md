# Golden Hour: Team Split and Parallel Plan (4 members)

Version 1.1 · 16 December 2026
Assumption: about **5 working days** after a half-day Day 0. If you have fewer days, use the cut list in section 7; the order of cuts is already decided so nobody argues about it mid-sprint.

## 1. How parallel work is possible

Four things are frozen on Day 0 and live in `contracts/`:
1. **Data pack format** (`api.types.ts`, `fixtures/pack.sample.json`)
2. **API contract** (`05_API_CONTRACT.md`)
3. **Shared test vectors** (`vectors/triage.json`, `vectors/select.json`)
4. **DB schema** (`04_DB_SCHEMA.md`, `db/schema.sql`)

Everyone builds against the **fixtures** first and swaps in real output at the integration checkpoints. Nobody waits for anybody on Day 1.

## 2. Roles at a glance

| Member | Role | Modules | Main folders |
|---|---|---|---|
| **M1** | Data, rules and clinical liaison | DATA, ENG-triage, i18n, field tests | `config/`, `data/raw|curated`, `pipeline/ingest.py|corridor.py`, `packages/engine/src/triage.ts`, `contracts/vectors/`, `tests/field/` |
| **M2** | Routing, gap engine and decision engine | GAP, ENG-select, pack | `pipeline/routing|select|gap|whatif|pack.py`, `packages/engine/src/select|exceptions|snap.ts`, OSRM |
| **M3** | Backend, admin and platform | API, ADMIN, INFRA | `api/`, `db/`, `docker-compose.yml`, `.github/`, `scripts/`, `web/dashboard/src/features/cards|admin` |
| **M4** | Frontend | HELPER, DASH | `web/helper/`, `web/dashboard/src/features/gapmap|whatif`, workspace root, `tests/e2e/` |

Load check: M4 has the most UI surface, so M3 owns the admin and cards pages, and M1 joins M4 for Tamil, accessibility and e2e testing from Day 4.

## 3. Dependencies and fixtures (who waits for whom, and what to use meanwhile)

| Consumer | Needs from | What | Use until it arrives | Real delivery |
|---|---|---|---|---|
| M4 helper | M1 | `triage()` | Stub that replays `vectors/triage.json` logic (the algorithm is in ARCHITECTURE 9.1, copy it) | End D1 |
| M4 helper | M2 | `select()`, `snapToPoint()` | Same: copy ARCHITECTURE 9.3 or call a thin stub returning `vectors/select.json` expected output | End D1 |
| M4 helper | M2 | Real pack | `fixtures/pack.sample.json` (synthetic) | D2 end |
| M4 helper | M1 | i18n strings | Own key list in `en.json` (M4 proposes keys D1 morning, M1 fills Tamil) | D2 |
| M4 dashboard | M3 | `/gaps`, `/stretches` | `fixtures/gaps.sample.geojson` served by MSW or static mock in `src/api/mocks` | D2 |
| M3 API | M2 | `gap_result`, packs in DB | `scripts/seed.sh` loads fixtures | D2 |
| M2 routing | M1 | `hospitals.csv` with coordinates | Any 10 real hospital coordinates in TN to test OSRM | M1 draft by D1 noon, checked version D2 |
| M2 gap | M1 | Demand points, rules | Generate points itself from `corridor.geojson` draft | D1 |
| M3 admin pages | M3 | own API | Swagger UI + seed | D1 |
| M1 | clinician | Review of questions, tiles, rules | Demo mode | D3 (or stay demo) |

## 4. Task lists

IDs are for the issue board. **Tier** from the PRD (A/B/C). *Done when* is the exit test.

### M1: Data, rules and clinical

| ID | Task | Tier | Done when |
|---|---|---|---|
| M1-01 | With team: choose corridor (50–100 km, enough Level 1 and Level 2/3 nearby). Write `config/corridor.yaml`. | A | File committed, `corridor-x` renamed if desired in all fixtures by search/replace |
| M1-02 | `data/curated/hospitals.csv` + `designations.csv`: hospitals on and around the corridor (include some well beyond the ends so the nearest Level 1 is not missed). Fields per `04_DB_SCHEMA`. Hand-check coordinates. Where a designation cannot be verified, mark source as "unverified, demo". | A | ≥ 10 hospitals, each with source, date, `coords_checked=1` |
| M1-03 | `pipeline/ingest.py`: `load_sources`, `match_hospitals` (name similarity + distance), `review_queue`; upsert into DB | A | `python -m pipeline ingest` fills `hospital`, `designation` |
| M1-04 | `pipeline/corridor.py`: split line into 1 km points in UTM 44N, both directions, IDs per FD-9; snap black spots if data exists | A (snap B) | 2 × km_range rows in `demand_point`; spot-check 5 on a map |
| M1-05 | `config/rules.yaml` + insert `rule_set 0.1-demo` | A | Matches `Rules` type; build refuses non-demo pack |
| M1-06 | `packages/engine/src/triage.ts` + `test/triage.test.ts` (all vectors + all 2^11 tile combinations) | A | Vitest green; decision < 100 ms |
| M1-07 | `config/i18n/en.json`, `ta.json` for every string (screens, errors, reasons, tile wording). Mark clinical text `"status":"draft"`. | A | No missing keys (script checks en vs ta) |
| M1-08 | Find a clinical reviewer. Write 20 scripted cases with expected colour **before** testing (`tests/field/cases.csv`). | A (reviewer: ongoing) | File committed; reviewer named or demo mode agreed in writing |
| M1-09 | Data quality report: completeness, unmatched records | B | One page in `docs/` |
| M1-10 | Field: time 8–10 road legs safely and lawfully; compare with OSRM; give M2 multipliers | B | `tests/field/legs.csv` |
| M1-11 | Legal checklist (LR-02 to LR-05) with owners and status | B | Table in `docs/` |
| M1-12 | Pair with M4 on Tamil layout, accessibility and e2e (D4) | A | Test pass on 320 px in Tamil |

### M2: Routing, gap and decision engine

| ID | Task | Tier | Done when |
|---|---|---|---|
| M2-01 | OSRM in Docker with Geofabrik Tamil Nadu extract; `docker compose up osrm` | A | `/route` returns a time for two corridor points |
| M2-02 | `pipeline/routing.py`: `/table` points × hospitals, direction-aware start bearing, hospital-to-hospital table; write `travel`, `hospital_travel`, `run` | A | 10 random points hand-checked against a map |
| M2-03 | `pipeline/select.py`: Python `select()` (start from `contracts/vectors/reference_select.py`, which already passes the vectors) | A | pytest runs `vectors/select.json` green |
| M2-04 | `packages/engine/src/select.ts`, `exceptions.ts`, `snap.ts` + tests | A | Vitest runs `vectors/select.json` green; `snap` tests: on-corridor, off-corridor, accuracy too low |
| M2-05 | `pipeline/gap.py`: `compute_gaps(category, period)` → `gap_result`, summary stats, GeoJSON per category/period | A | Matches `GapCollection` type; `km_over_*` correct |
| M2-06 | `pipeline/pack.py`: build, validate (size, hash, every hospital checked, 3 nearest per group), publish, rollback | A | Pack passes schema check and is < 500 KB |
| M2-07 | `pipeline/whatif.py`: `apply(changes)`, `diff(base, scenario)` from the `travel` table | B | `/whatif` example reproduces the contract numbers on fixtures |
| M2-08 | Direct vs staged comparison with 30 and 120 min stabilise scenarios | B | Columns `staged_sec_30/120` filled |
| M2-09 | Day/night multipliers in `config/speeds.yaml` (placeholders until M1-10) | A | Labelled in pack and dashboard |

### M3: Backend, admin and platform

| ID | Task | Tier | Done when |
|---|---|---|---|
| M3-01 | Repo bootstrap: `README`, `.env.example`, `docker-compose.yml`, CI (lint, pytest, vitest, contract check), `CODEOWNERS`, branch protection | A | CI green on an empty PR (**D0, unblocks everyone**) |
| M3-02 | DB: `001_init.sql` from `db/schema.sql`, migration runner, `scripts/seed.sh` (loads fixtures, 2 users) | A | `./scripts/seed.sh` gives a working API with sample pack (**D0–D1**) |
| M3-03 | Routes: `/health`, `/packs/*`, `/exceptions/{corridor}` (regenerate on change) | A | Helper fetches fixture pack through the API with correct hash |
| M3-04 | Routes: `/events` (privacy filter), `/alerts/mock` | A | Rejects `lat`/`lon`; duplicates ignored |
| M3-05 | Auth + admin routes: login, hospitals, exceptions, rules approve, packs publish/rollback, cases, alerts, audit log | A | Admin creates an exception → `/exceptions` changes within 1 s |
| M3-06 | Routes: `/gaps`, `/gaps/stretches`, `/whatif` (calls M2 functions), `GAPS_PUBLIC` switch | A (whatif B) | Responds with fixtures on seed data |
| M3-07 | `/cards` CSV (A) and PDF (B) | A / B | Columns exactly as contract |
| M3-08 | Dashboard pages: Login, Admin (exception form with expiry, hospital table, rules approval), Cases (case log + mock alerts), Cards | A | Demo step 5 doable without Swagger |
| M3-09 | `/nearby` fallback via OSRM | B | Returns candidates; no coordinates in logs |
| M3-10 | Deploy with HTTPS, daily backup, runbook (publish, rollback, record exception, take offline); export `openapi.json` and fail CI on drift | A | Public URL works on a phone |

### M4: Frontend

| ID | Task | Tier | Done when |
|---|---|---|---|
| M4-01 | `pnpm` workspace, helper and dashboard Vite scaffolds, design tokens (spacing, type, colour, focus), shared EmergencyBar | A | Both apps run; tokens committed |
| M4-02 | Helper shell: state machine (HOME, ASKING, RESULT, HANDOVER, KM_ENTRY, OFF_COVERAGE), Home screen, EmergencyBar on every screen, safety text, DEMO banner | A | Every screen shows 108/112; Playwright asserts it |
| M4-03 | Question screens Q1–Q5 (one per screen, tiles with icons, back clears later answers), wired to `triage()` | A | All paths in `vectors/triage.json` reachable by UI |
| M4-04 | Location: GPS watch in parallel with questions, km entry, off-coverage screen, direction question | A | Simulated GPS works; denied → km entry |
| M4-05 | Result screen: colour + text + icon, hospital card (level, gov/private, time, km, reason, verification, data date), alternatives, staged plan, "Call 108" first | A | All 7 `select.json` outcomes render correctly |
| M4-06 | Actions: navigate (map URL), call hospital (only if verified phone), handover card, mock alert, "108 told me another hospital" (B) | A | Handover card shows signs, count, time, location, hospital |
| M4-07 | Pack store: fetch manifest/pack/exceptions, SHA-256 verify, atomic swap, stale warning; event queue in IndexedDB; service worker (Workbox) | A | Flight-mode test passes (acceptance 1) |
| M4-08 | i18n switch without losing answers; Tamil layout at 320 px | A | Language toggle mid-question keeps state |
| M4-09 | Dashboard map: Leaflet, coloured 1 km segments, category and day/night filters, summary panel (affected km, median, worst), worst stretches, synthetic banner | A | Matches `gaps.sample.geojson` |
| M4-10 | What-if UI: pick hospital change, show before/after | B | Uses `/whatif` contract |
| M4-11 | Perf and accessibility: bundle size, Lighthouse, 48 px targets, contrast, keyboard focus | A | Report numbers vs NFR-02/03/05/06 |
| M4-12 | Playwright e2e: offline, GPS denied, off corridor, Tamil | A | CI runs them |

## 5. Timeline

| Day | M1 | M2 | M3 | M4 | Checkpoint |
|---|---|---|---|---|---|
| **D0** (half day, all together) | Pick corridor (M1-01); start clinician search | Read ARCH 9; start OSRM download | Repo, CI, compose, seed (M3-01/02) | Workspace + scaffolds (M4-01) | **Contract freeze.** All four read `docs/`, sign off FD-1 to FD-14 |
| **D1** | Hospital CSV draft; rules.yaml; triage.ts | OSRM up; select.py + select.ts; reference vectors green | Packs/exceptions/events/alerts routes | Helper shell, Q1–Q5, EmergencyBar | **End D1: "contract smoke".** Each module green on fixtures. Helper runs the full flow on the sample pack offline |
| **D2** | Checked hospitals; corridor points; i18n en/ta | Travel table; gap engine; first real pack | Admin routes, auth, gaps routes | Result screen, actions, pack store, service worker | **Real pack v0** published through the API |
| **D3** | 20 scripted cases; clinician review; ingest polish | Pack builder hardening; day/night; what-if (B) | Admin pages, cards CSV, deploy | Dashboard map, stretches, location flows | **Integration:** helper on real pack, dashboard on real gaps, exception demo works end to end |
| **D4** | Field legs; Tamil proofread; e2e with M4; run 20 cases | Adjust multipliers; validate 10 points | Hardening, rate limits, backups, runbook | Perf, a11y, Playwright, what-if UI (B) | **Feature freeze at start of D4.** Only fixes after that |
| **D5** | Validation report; legal checklist | Pack/version freeze | Final deploy, rollback rehearsal | Demo polish, QR/cards | **Demo rehearsal x2, flight-mode test on a real phone, submission** |

## 6. Working agreements

- **Stand-up** 10 minutes each morning: yesterday, today, blocked. A blocker means a message within 30 minutes of finding it, not at the next stand-up.
- **Small PRs** (under about 400 lines), reviewed within 4 hours by one other member. `main` must always run the demo.
- **Contract change** follows `05_API_CONTRACT.md` section 8. Never "just add a field" locally.
- **Fixtures are sacred:** if you need different sample data, add a new fixture file instead of editing the shared one.
- **Never hide uncertainty:** any unverified fact keeps `verification` and `source`. No one writes clinical text as if it were approved.
- **No generative AI in the decision path**, and no personal data in logs, ever.
- **Safety gate:** nobody removes the DEMO banner or the 108/112 bar without all four agreeing.

## 7. Cut list (if time is short)

Cut in this order, top first:
1. PDF export, outcome layer (FR-37), transfer reports (FR-40)
2. Call-taker mode (FR-23), optional notes (FR-17), "108 told me another hospital" (FR-21)
3. What-if (FR-31) and staged-vs-direct comparison (FR-30)
4. `/nearby` fallback, GeoJSON export (FR-34), black-spot snapping (FR-27)
5. Admin pages beyond the exception form

**Never cut:** 108/112 on every screen, verification warnings and data date, the DEMO banner, shared test vectors, offline flow, "Not sure = serious".

## 8. Definition of done (per task)

Code reviewed, tests passing in CI, sources recorded for any data, docs updated if behaviour changed, and no unapproved clinical text shown as approved.

## 9. Final demo checklist

- [ ] Phone in flight mode after first load gives a correct suggestion from a simulated GPS point
- [ ] All Q1–Q5 paths and all 11 tiles covered by automated tests
- [ ] 20 scripted cases run; none under-rated against the doctor
- [ ] Gap dashboard shows affected km, median gap, worst gap, and a worst-three list
- [ ] Exception entered in admin changes the phone's suggestion with a reason
- [ ] Every result shows verification status and data date
- [ ] No personal data in DB or logs (spot-check `case_event`)
- [ ] Tamil works at 320 px
- [ ] Known limits written down (no dispatch, no diagnosis, designation is not availability, synthetic data labelled)
