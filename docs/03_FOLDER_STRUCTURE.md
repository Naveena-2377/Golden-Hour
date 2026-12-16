# Golden Hour: Repository and Folder Structure

Version 1.1 · 16 December 2026
Single monorepo: `golden-hour/`. Every folder has exactly one owner (M1–M4, see `06_TEAM_SPLIT.md`). Work only inside your own folders; changes to someone else's folder go through a pull request they review.

## 1. Tree

```
golden-hour/
├── README.md                      M3   how to run everything in 5 commands
├── .env.example                   M3   all env vars from ARCHITECTURE section 14
├── .gitignore                     M3
├── .github/
│   ├── CODEOWNERS                 M3   maps folders below to owners
│   └── workflows/ci.yml           M3   lint + tests + contract check
├── docker-compose.yml             M3   proxy, api, osrm, volumes
├── package.json                   M4   pnpm workspace root
├── pnpm-workspace.yaml            M4
├── pyproject.toml                 M3   shared Python deps (pipeline + api)
│
├── docs/                          ALL  the 6 spec files (this pack). Changes need all-4 ack
│   ├── 01_PRD.md
│   ├── 02_ARCHITECTURE.md
│   ├── 03_FOLDER_STRUCTURE.md
│   ├── 04_DB_SCHEMA.md
│   ├── 05_API_CONTRACT.md
│   └── 06_TEAM_SPLIT.md
│
├── contracts/                     ALL  FROZEN on Day 0. The thing that makes parallel work possible
│   ├── api.types.ts                    TypeScript types for pack, API, engine I/O
│   ├── openapi.json                M3   exported from FastAPI in CI; must match 05_API_CONTRACT.md
│   ├── fixtures/                       sample payloads everyone develops against
│   │   ├── pack.sample.json
│   │   ├── exceptions.sample.json
│   │   ├── gaps.sample.geojson
│   │   └── manifest.sample.json
│   └── vectors/                    M1   shared test cases (Python and TS both run these)
│       ├── triage.json
│       └── select.json
│
├── config/                        M1
│   ├── corridor.yaml                   corridor id, name, highway, km range, direction labels
│   ├── rules.yaml                      thresholds, destination rules, required capabilities
│   ├── speeds.yaml                     day/night multipliers (labelled assumptions)  [M2 edits values]
│   └── i18n/
│       ├── en.json                     all UI strings
│       └── ta.json                     Tamil strings (clinical text marked "draft")
│
├── data/
│   ├── raw/                       M1   downloaded sources, never edited by hand
│   │   ├── osm/                        Geofabrik extract
│   │   ├── taei_list.*  nk48_list.*  pmjay_list.*  abdm_*.*  blackspots.*
│   ├── curated/                   M1   hand-checked CSV/GeoJSON: hospitals, designations, corridor line
│   │   ├── hospitals.csv
│   │   ├── designations.csv
│   │   └── corridor.geojson
│   └── out/                       M2   generated, git-ignored except packs/
│       ├── golden.db                   SQLite (git-ignored)
│       ├── gaps/                       GeoJSON per category/period
│       └── packs/{corridor}/{version}.json + manifest.json
│
├── pipeline/                      M1 + M2   Python package
│   ├── __init__.py
│   ├── ingest.py                  M1   load_sources, match_hospitals, review_queue
│   ├── corridor.py                M1   split(line, 1000) in UTM 44N, snap_black_spots
│   ├── routing.py                 M2   OSRM /table, direction-aware, hospital-to-hospital
│   ├── select.py                  M2   Python reference select() (mirror of engine)
│   ├── gap.py                     M2   select(), compute_gaps(category, period)
│   ├── whatif.py                  M2   apply(changes), diff(base, scenario)
│   ├── pack.py                    M2   build, validate, publish, rollback
│   └── cli.py                     M2   `python -m pipeline <command>`
│
├── api/                           M3   FastAPI service
│   ├── main.py                         app factory, CORS, routers, error handler
│   ├── settings.py                     env parsing
│   ├── db.py                           connection, migrations runner
│   ├── models.py                       Pydantic request/response models (mirror api.types.ts)
│   ├── auth.py                         login, JWT, role dependency
│   ├── routes/
│   │   ├── packs.py                    manifest, pack, exceptions
│   │   ├── nearby.py
│   │   ├── events.py
│   │   ├── alerts.py
│   │   ├── gaps.py                     gaps, stretches, whatif
│   │   ├── cards.py                    CSV / PDF
│   │   └── admin.py                    hospitals, exceptions, outcomes, reports, rules, packs, cases
│   ├── services/                       business logic kept out of routes
│   └── migrations/001_init.sql         generated from 04_DB_SCHEMA.md
│
├── packages/
│   └── engine/                    M1 (triage) + M2 (select)   pure TypeScript, no DOM
│       ├── package.json
│       ├── src/
│       │   ├── types.ts                re-exports contracts/api.types.ts
│       │   ├── triage.ts          M1
│       │   ├── select.ts          M2
│       │   ├── exceptions.ts      M2   split_by_exception
│       │   ├── snap.ts            M2   haversine, nearest point, off-corridor, period
│       │   └── index.ts
│       └── test/
│           ├── triage.test.ts     M1   runs contracts/vectors/triage.json + all 2^11 tile combos
│           └── select.test.ts     M2   runs contracts/vectors/select.json
│
├── web/
│   ├── helper/                    M4   passer-by PWA
│   │   ├── index.html
│   │   ├── vite.config.ts              vite-plugin-pwa config, precache list
│   │   ├── public/
│   │   │   ├── packs/                  bundled pack + manifest for serverless mode
│   │   │   ├── exceptions.json
│   │   │   └── icons/  fonts/          subset Tamil font
│   │   └── src/
│   │       ├── main.tsx
│   │       ├── app/                    App.tsx, state machine (reducer), routes by state
│   │       ├── screens/                Home, Question, KmEntry, OffCoverage, Result, Handover, Safety
│   │       ├── components/             EmergencyBar (108/112), BigButton, TileGrid, HospitalCard, StageList, Banner
│   │       ├── geo/                    gps.ts (watch, accuracy), kmLookup.ts
│   │       ├── store/                  packStore.ts (fetch, verify, swap), eventQueue.ts (IndexedDB)
│   │       ├── i18n/                   t(), language switch (reads config/i18n via build step)
│   │       ├── styles/                 tokens.css, base.css
│   │       └── sw.ts                   service worker (Workbox strategies)
│   │
│   └── dashboard/                 M4 (map)  M3 (admin)
│       ├── index.html
│       ├── vite.config.ts
│       └── src/
│           ├── main.tsx
│           ├── api/                    client.ts (typed fetch), mocks/ (fixtures for offline dev)
│           ├── pages/                  GapMapPage, CardsPage, AdminPage, CasesPage, LoginPage
│           ├── features/
│           │   ├── gapmap/        M4   Leaflet map, legend, filters, summary panel, worst stretches
│           │   ├── whatif/        M4   scenario form + before/after view
│           │   ├── cards/         M3   cards table + CSV/PDF download
│           │   └── admin/         M3   exception form, hospital table, rules approval, mock alerts, case log
│           ├── components/             shared UI (Button, Table, Select, Toast)
│           └── styles/
│
├── tests/
│   ├── python/                    M2 + M3   pytest: gap, select vectors, api routes
│   ├── e2e/                       M4        Playwright: offline flow, GPS denied, Tamil, 320 px
│   └── field/                     M1        20 scripted cases + doctor's answers (CSV), road-leg timing sheet
│
└── scripts/                       M3
    ├── dev.sh                          start api + helper + dashboard
    ├── seed.sh                         load sample hospitals + sample pack for UI-only dev
    └── export_openapi.py
```

## 2. Conventions

**Branches:** `main` is always demo-able. Work on `m{N}/{short-topic}` (e.g. `m4/result-screen`). Merge by pull request, one reviewer from another member. Squash merge.
**Commits:** `feat(helper): ...`, `fix(api): ...`, `data(hospitals): ...`, `docs: ...`, `test: ...`.
**CODEOWNERS:** each folder above maps to its owner; `contracts/` and `docs/` require all four.
**Language style:** Python with `ruff` + `black`; TypeScript with `eslint` + `prettier`, `strict: true`.
**Names:** Python `snake_case`; TypeScript `camelCase` in code, but **JSON on the wire uses `snake_case`** (the contract says so everywhere). The API client converts nothing; types in `api.types.ts` use the wire names.
**IDs:** hospital `H001`, demand point `P0420F`, case UUID v4, pack version `YYYY.MM.N`.
**Secrets:** none in the repo. `.env` is git-ignored; `.env.example` is committed.
**Large files:** OSM extract and generated DB are git-ignored; document download commands in `README.md`.

## 3. Quick start (target for README)

```bash
pnpm install && pip install -e .          # 1. dependencies
cp .env.example .env                      # 2. config
./scripts/seed.sh                         # 3. sample data + sample pack (no OSRM needed)
./scripts/dev.sh                          # 4. api :8000, helper :5173, dashboard :5174
pnpm -r test && pytest                    # 5. all tests, including shared vectors
```
UI developers never need OSRM or real data: `seed.sh` installs the fixtures from `contracts/fixtures/` as the current pack and gap results.
