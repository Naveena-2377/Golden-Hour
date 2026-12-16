# Golden Hour: Architecture

Version 1.1 · 16 December 2026
Requirement IDs refer to `01_PRD.md`. Data shapes are defined once in `05_API_CONTRACT.md` and `contracts/api.types.ts`; this file explains how the pieces fit.

---

## 1. Key decisions

| # | Decision | Reason |
|---|---|---|
| D1 | Heavy work happens **in advance**; the phone only looks up and filters | Speed, offline use |
| D2 | The decision engine runs **in the browser** as a pure TypeScript package | Works when the network fails; portable to React Native later |
| D3 | PWA now, not a native app | A passer-by cannot wait for a store install; fastest to prototype |
| D4 | Fixed rule table, no AI model in the decision path | Predictable, testable, approvable |
| D5 | Rules, hospital data and code are versioned separately | Change data without releasing code |
| D6 | Server is optional during an incident | No single point of failure |
| D7 | **Contract first**: one data-pack format, one API contract, shared test vectors | Four people build in parallel against fixtures |
| D8 | Python and TypeScript `select()` both exist and pass the same vectors | Server fallback and pipeline match the phone |

## 2. System context

```
 Passer-by ──┐                                ┌── 108 / 112 (phone call)
 Call-taker ─┤                                ├── Phone map app (navigation)
             ▼                                │
        ┌──────────────── Golden Hour system ─┴──┐
        │  Helper PWA   Dashboard   API   Pipeline│
        └────▲──────────────▲──────────────▲──────┘
             │              │              │
   Clinical reviewer   District committee  Data admin
                                            ▲
              OSM · G.O.s · TAEI · NK-48 · PM-JAY · ABDM · black spots
```

## 3. Containers

```
OFFLINE / BATCH                    SERVER                         CLIENT
┌──────────────────┐   publish   ┌──────────────┐   HTTPS    ┌─────────────────┐
│ Data pipeline    │────────────▶│ Static packs │───────────▶│ Helper PWA      │
│ Python/GeoPandas │             │ (JSON)       │            │  service worker │
│  ├ OSRM (Docker) │             ├──────────────┤            │  engine (TS)    │
│  └ gap engine    │──▶ SQLite ◀▶│ FastAPI      │◀──events───│  cached pack    │
└──────────────────┘             │              │            └─────────────────┘
                                 │              │───────────▶┌─────────────────┐
                                 └──────────────┘            │ Dashboard       │
                                                             │ (Leaflet)       │
                                                             └─────────────────┘
```

| Component | Responsibility | Language | Owner |
|---|---|---|---|
| Data pipeline (`ingest`, `corridor`) | Import, clean, match hospitals, build demand points | Python | M1 |
| Routing + gap (`routing`, `gap`, `whatif`, `pack`) | OSRM times, gaps, what-if, build and validate pack | Python | M2 |
| OSRM | Road time and distance from OSM data | Docker | M2 |
| SQLite | Hospitals, designations, exceptions, results, logs | SQL | M3 |
| FastAPI | Packs, exceptions, fallback, logs, mock alerts, admin, exports | Python | M3 |
| `packages/engine` | `triage()`, `select()`, location snapping | TypeScript | M1 (triage), M2 (select), shared tests |
| Helper PWA | Location, questions, result, offline | TypeScript/React | M4 |
| Dashboard | Gap map, what-if, cards, admin pages | TypeScript/React | M4 (map), M3 (admin) |

## 4. Two layers

- **Planning layer:** pipeline + OSRM + gap engine + dashboard. Runs on demand or on a schedule.
- **Live layer:** helper PWA + data pack. No heavy computation. This is what must survive without a network.

## 5. Technology stack (frozen)

| Area | Choice |
|---|---|
| Pipeline | Python 3.11, pandas, GeoPandas, pyproj, requests |
| Routing | OSRM (Docker) with a Geofabrik Tamil Nadu extract |
| API | FastAPI, Uvicorn, SQLAlchemy Core or plain `sqlite3`, Pydantic v2, python-jose (JWT), passlib (bcrypt) |
| DB | SQLite (WAL mode), foreign keys ON |
| Helper | Vite, React 18, TypeScript, `vite-plugin-pwa` (Workbox), no UI kit, hand-written CSS with tokens |
| Dashboard | Vite, React 18, TypeScript, Leaflet (+ `react-leaflet`), OSM tiles |
| Engine | TypeScript, no DOM dependency, Vitest |
| Tests | pytest, Vitest, Playwright (offline e2e) |
| Infra | Docker Compose, Caddy or nginx for HTTPS and static files |
| Monorepo | pnpm workspaces (TS) + `pyproject.toml` (Python) |

If the 200 KB app budget is at risk, alias React to Preact. Do not add other runtime libraries to the helper without agreeing it first.

## 6. Deployment

One small Linux server with Docker Compose: `proxy` (HTTPS, static files for helper, dashboard and packs), `api` (FastAPI), `osrm`, and a SQLite volume. `pipeline` runs as a one-off job. Back up SQLite and published packs daily.

**Prototype shortcut:** the helper is also deployable as pure static files on any static host with `web/helper/public/packs/` containing the current pack. With `VITE_API_BASE` unset it runs with **no server at all** (events stay in the offline queue, exceptions fall back to the bundled `exceptions.json`). This keeps the demo alive if the server fails.

## 7. Failure behaviour

| Failure | Behaviour |
|---|---|
| No network after first load | Full flow from cache; show data date |
| No network on first ever visit | Cannot load. Printed cards and calling 108 are the fallback |
| Server down | Same as offline; events queue on the device |
| GPS denied or poor | Kilometre entry |
| Outside corridor | Online fallback (`/v1/nearby`), else 108/112 only |
| Pack corrupt (hash mismatch) | Keep the previous good pack |
| No suitable hospital found | "Call 108" screen; never an empty or guessed result |
| Pack older than `stale_data_days` | Warning banner, flow still works |
| Exceptions file unreachable | Use cached; if none, treat all as "designated, not currently verified" |

## 8. Data flow

### 8.1 Planning workflow
```
Import sources → human check of hospitals → build 1 km points → OSRM times
 → gap per category → review on dashboard → clinician approves rules
 → publish pack vN → phones fetch it → monitor exceptions → republish
```

### 8.2 Live (helper) sequence
```
Phone                         Service worker / cache                Server (optional)
 │ open app ──────────────────▶ serve shell (cache-first)
 │ GET manifest (3 s timeout) ─▶ network-first, else cached ───────▶ /v1/packs/{c}/manifest
 │   if version changed: fetch pack, verify SHA-256, swap atomically
 │ GET exceptions (3 s) ───────▶ network-first, else cached ───────▶ /v1/exceptions/{c}
 │ tap Start → GPS ‖ questions
 │ triage(answers) → colour
 │ snap GPS → point → select(colour, point, pack, exceptions, now)
 │ render result
 │ events → IndexedDB queue ───────────── when online ─────────────▶ POST /v1/events
```

### 8.3 Exception update
```
Hospital or control room reports "CT down" → admin records it with expiry
 → exceptions.json republished (small, separate from the pack)
 → phones fetch it when online → that hospital is skipped with a reason
 → expiry passes → status returns to "designated, not currently verified"
```

## 9. Normative algorithms

These are the reference behaviour. Python and TypeScript implementations must produce identical results on `contracts/vectors/*.json`.

### 9.1 Triage (TypeScript, `packages/engine/src/triage.ts`)

```ts
type Answers = { casualties?: 'one'|'two'|'three_plus'|'unsure';
  awake?: 'yes'|'no'|'unsure'; breathing?: 'yes'|'no'|'unsure';
  signs?: string[]; canWalk?: 'yes'|'no'|'unsure' };

function triage(a: Answers): {colour?: 'red'|'yellow'|'green', next?: string, reasons: string[]} {
  if (!a.casualties) return {next: 'Q1', reasons: []};
  if (a.casualties !== 'one') return {colour: 'red', reasons: ['multiple']};
  if (!a.awake) return {next: 'Q2', reasons: []};
  if (a.awake !== 'yes') {
    if (!a.breathing) return {next: 'Q3', reasons: []};
    return {colour: 'red', reasons: a.breathing === 'yes'
      ? ['not_responsive'] : ['not_responsive', 'breathing']};
  }
  if (a.signs === undefined) return {next: 'Q4', reasons: []};
  if (a.signs.length) return {colour: 'red', reasons: a.signs};
  if (!a.canWalk) return {next: 'Q5', reasons: []};
  return {colour: a.canWalk === 'yes' ? 'green' : 'yellow', reasons: []};
}
```
Going back clears all later answers. "Add more details" on a Red result can enrich the handover card but can never lower the colour. When `breathing` is `no` or `unsure`, the UI shows "Tell 108 now".

### 9.2 Exception filter

```
split_by_exception(cands, required_caps, exceptions, now):
  for each candidate hospital h:
    hit = first exception e where e.hospital_id == h
          and e.capability in required_caps
          and e.from_ts <= now < e.until_ts
    if hit: skipped.append({hospital_id: h, capability: e.capability, until_ts: e.until_ts})
    else:   ok.append(candidate)
```

### 9.3 Destination selection (`packages/engine/src/select.ts` and `pipeline/select.py`)

`first(list, level=set, ownership=str, max_metres=int)` returns the first element of the already-sorted list matching all given filters, or `None`.

```python
def select(colour, cands, cfg, exceptions, now):
    ok, skipped = split_by_exception(cands, cfg.required[colour], exceptions, now)
    ok.sort(key=lambda c: (c.seconds, c.ownership != 'gov', c.level, c.id))

    if colour == 'red':
        near = first(ok, level={1}, max_metres=cfg.red_l1_max_km * 1000)
        l1   = near or first(ok, level={1})
        stab = first(ok, level={2, 3})
        if near:
            plan = [near];      reason = 'L1_WITHIN_RANGE'
        elif stab and (l1 is None or stab.seconds < l1.seconds):
            plan = [stab, l1] if l1 else [stab]
            reason = 'STABILISE_FIRST' if l1 else 'NO_L1_FOUND'
        elif l1:
            plan = [l1];        reason = 'L1_NO_NEARER_OPTION'
        else:
            plan = [];          reason = 'NONE'
    else:
        levels = {2, 3} if colour == 'yellow' else {1, 2, 3}
        pick = (first(ok, level=levels, ownership='gov')
                or first(ok, ownership='gov')
                or first(ok))
        plan = [pick] if pick else []
        reason = 'PREFERRED' if pick else 'NONE'

    alts = [c for c in ok if c not in plan][:2]
    return Result(plan, alts, reason, skipped)
```

Rules for the second leg: its time and distance come from the pack's `h2h` table (stabilising hospital to Level 1) and are shown separately. `seconds` for every leg is `round(base_seconds * speed[period])`. `reason = NONE` means the UI shows the "Call 108" screen. If a nearer private hospital is not preferred for Yellow or Green, it appears as an alternative.

### 9.4 Location and snapping

```
getCurrentPosition(enableHighAccuracy, timeout 10 s); keep watching for a better fix
if accuracy > gps_max_error_m        → ask for kilometre marker
p = nearest demand point (haversine)
if distance(p) > off_corridor_m      → off-coverage path
direction: GPS heading only if moving; otherwise, if the two directions give
different suggestions, ask "Which side are you on? Towards <A> / <B>"
(skippable: then use the option with the smaller worst-case time)
period = day/night from device time and pack.speed.night_from / night_to
```
Raw GPS never leaves the device on the corridor path. Only the demand point ID is logged.

### 9.5 Client state machine

```
HOME → ASKING(Q1..Q5) → RESULT → HANDOVER
          │                ▲  └→ HOSPITAL_OVERRIDE (108 said otherwise)
          └→ KM_ENTRY ─────┘
Location state (parallel): IDLE → LOCATING → FIXED | MANUAL | OFF_COVERAGE | DENIED
```
RESULT waits for location only if it is not yet FIXED, and offers kilometre entry after 10 seconds.

### 9.6 Gap engine (pipeline)

```
emergency = nearest hospital with is_emergency (FD-6)
suitable  = Red: nearest Level 1 meeting required caps · Yellow/Green: preferred group
gap       = t(suitable) − t(emergency)
direct    = t(point → L1)
staged    = t(point → stab) + stabilise + handover + t(stab → L1)
```
Routing notes: set OSRM start bearing per direction so U-turns across a median are not assumed; route one-way from crash to hospital. Include hospitals well beyond the corridor so the nearest Level 1 is not missed. Keep the 3 nearest per (level, ownership) group at each point in the pack so no rule runs out of candidates.

## 10. Offline strategy

- App shell: precached, cache-first.
- Manifest and exceptions: network-first with 3 s timeout, then cache.
- Pack: download the new version, verify SHA-256 against the manifest, then swap. On failure keep the old pack.
- Events: queued in IndexedDB, sent when online (batch, retry with backoff).
- No map tiles in the helper app; navigation is handed to the phone's map app (`geo:` / Google Maps URL).
- Warn when the pack is older than `stale_data_days`.
- Engine has no DOM or browser API dependency so it can move to React Native unchanged.

## 11. Privacy, security, logging

- `case_id` is a random UUID per incident. Events store demand point ID, answers, rule and pack versions. **No** raw GPS, name, phone or photo.
- `/v1/nearby` receives coordinates for that request only; they are neither stored nor logged (disable access-log query/body for that route).
- HTTPS, strict content security policy, hashed admin passwords (bcrypt), role checks, input validation, rate limits.
- Proposed log retention: 90 days, subject to legal review.
- Packs carry `demo: true` until the rule set is `approved`; `pack.py publish` refuses otherwise.

## 12. Performance budgets

| Item | Budget |
|---|---|
| Decision (`triage` + `select`) | < 100 ms on a low-cost Android phone |
| App shell (compressed) | < 200 KB |
| Pack (compressed) | < 500 KB (100 km × 2 directions × ≤ 18 candidates is well within this) |
| First load, slow 3G | < 8 s usable |
| `/v1/gaps` response | < 1 s for one corridor |

## 13. Testing strategy

| Level | What |
|---|---|
| Unit | Every triage path, all 2^11 tile combinations, every destination branch |
| Shared vectors | Same JSON cases in `contracts/vectors/` run in Python and TypeScript |
| Contract | API responses validated against `api.types.ts` / OpenAPI in CI |
| Data checks | No missing coordinates or source; no hospital outside the region; every pack hospital has `coords_checked = 1` |
| End to end | Playwright: offline, GPS denied, off corridor, Tamil, 320 px |
| Field | 8–10 road legs, 20 scripted cases, lay-user timing, weak network |

## 14. Configuration and environment

| Variable | Used by | Example |
|---|---|---|
| `DATABASE_URL` | api, pipeline | `sqlite:///data/out/golden.db` |
| `OSRM_URL` | pipeline, api | `http://osrm:5000` |
| `JWT_SECRET` | api | long random string |
| `GAPS_PUBLIC` | api | `true` in prototype so the dashboard needs no login |
| `CORS_ORIGINS` | api | `http://localhost:5173,http://localhost:5174` |
| `PACK_DIR` | api | `data/out/packs` |
| `VITE_API_BASE` | helper, dashboard | `http://localhost:8000` (unset = helper runs serverless) |
| `VITE_CORRIDOR_ID` | helper, dashboard | `corridor-x` |

Default ports: API 8000, helper 5173, dashboard 5174, OSRM 5000.

## 15. Prototype → actual product

| Prototype | Next step |
|---|---|
| Web PWA | Same PWA installed to home screen, printed QR cards; then React Native shell reusing `packages/engine` |
| Bundled/static pack | Signed packs, background sync |
| Mock alert | Real 108 / hospital integration after approvals |
| One corridor | More corridors, then statewide |
| Demo banner | Removed only after LR-01 sign-off |
