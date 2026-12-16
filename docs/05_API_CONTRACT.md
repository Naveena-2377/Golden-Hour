# Golden Hour: API and Data Contract

Version 1.1 · 16 December 2026 · **Frozen on Day 0.** Owner: M3 (server) with all four members signing.
Sources of truth, in order: this file → `contracts/api.types.ts` → `contracts/fixtures/*` → `contracts/vectors/*`. FastAPI's generated OpenAPI must match this file; CI exports it to `contracts/openapi.json` and fails on drift.

## 1. General rules

| Topic | Rule |
|---|---|
| Base URL | `{API_BASE}/v1` (dev: `http://localhost:8000/v1`) |
| Format | JSON, UTF-8. Field names are **snake_case** on the wire. |
| Time | ISO 8601 UTC strings, e.g. `2026-12-16T10:00:00Z` |
| Auth | `Authorization: Bearer <token>` for admin routes. Roles: `admin`, `reviewer` (reviewer is a superset only for rule approval). Public routes need no auth. |
| Prototype switch | `GAPS_PUBLIC=true` makes `GET /gaps`, `/gaps/stretches`, `/whatif`, `/cards` public so the dashboard map works without login. Admin write routes always need a token. |
| CORS | Allowed origins from `CORS_ORIGINS`. |
| Rate limits | Public POST routes: 60 requests/minute/IP (HTTP 429 with `Retry-After`). |
| Pagination | `limit` (default 50, max 200) and `offset` on list routes. Response: `{ "items": [...], "total": n }`. |
| Caching | Packs: `Cache-Control: public, max-age=31536000, immutable` (version in URL). Manifest and exceptions: `no-cache`. |
| Privacy | No request or response may carry a helper's name, phone, photo or raw GPS, except `/nearby` request coordinates, which are not stored or logged. |
| Idempotency | `POST /events` is idempotent on `(case_id, seq)`. |

### Error format (all non-2xx)
```json
{ "error": { "code": "VALIDATION_ERROR", "message": "human readable", "details": { "field": "..." } } }
```
| HTTP | `code` | When |
|---|---|---|
| 400 | `VALIDATION_ERROR` | Bad body or query |
| 400 | `PRIVACY_REJECTED` | Payload contains `lat`/`lon`/name/phone keys where forbidden |
| 401 | `UNAUTHORIZED` | Missing or bad token |
| 403 | `FORBIDDEN` | Role not allowed (e.g. reviewer-only action) |
| 404 | `NOT_FOUND` | Unknown corridor, version, hospital or case |
| 409 | `CONFLICT` | e.g. publishing a non-demo pack with a draft rule set, duplicate version |
| 422 | `OUT_OF_COVERAGE` | `/nearby` point outside the supported region |
| 429 | `RATE_LIMITED` | Too many requests |
| 503 | `ROUTING_UNAVAILABLE` | OSRM down on `/nearby` |

## 2. Shared enums

| Name | Values |
|---|---|
| `Colour` / `category` | `red`, `yellow`, `green` |
| `period` | `day`, `night` |
| `dir` | `F` (increasing km), `R` (decreasing km) |
| `capability` | `emergency`, `surgery`, `ct`, `blood` |
| `ownership` | `gov`, `private` |
| `verification` | `designated_not_verified`, `verified_recent`, `stale` (client may derive `stale` from `source_date` and `stale_data_days`) |
| `reason` (select) | `L1_WITHIN_RANGE`, `STABILISE_FIRST`, `L1_NO_NEARER_OPTION`, `NO_L1_FOUND`, `PREFERRED`, `NONE` |
| triage `reasons` | `multiple`, `not_responsive`, `breathing`, `T01`…`T11` |

## 3. Public endpoints (helper app)

### GET `/health`
`200 { "status": "ok", "time": "2026-12-16T10:00:00Z" }`

### GET `/packs/{corridor}/manifest`
Current pack pointer. Fixture: `fixtures/manifest.sample.json`.
```json
{ "pack_id": "corridor-x", "version": "2026.12.1", "sha256": "<hex>", "size_bytes": 4821,
  "built_at": "2026-12-16T09:00:00Z", "demo": true, "rules_version": "0.1-demo",
  "pack_url": "/v1/packs/corridor-x/2026.12.1" }
```
`sha256` is of the exact bytes served at `pack_url`. `404` if no pack is published.

### GET `/packs/{corridor}/{version}`
The data pack (shape: `Pack` in `api.types.ts`, fixture `fixtures/pack.sample.json`). Key invariants:
- `points[].cands` are `[hospital_id, base_seconds, metres]`, the 3 nearest per (level, ownership) group per point.
- `points[].id` follows `P{km*10 as 4 digits}{F|R}`.
- `h2h[stab_hospital][l1_hospital] = [seconds, metres]` for the second leg of a staged plan.
- `hospitals[*].level` is the best (lowest number) designated level. Every hospital has `coords_checked = 1` in the DB.
- `speed.day`/`speed.night` multiply `base_seconds`; night is between `night_from` and `night_to` device-local time.
- `demo: true` while the rule set is not approved.

### GET `/exceptions/{corridor}`
Fixture: `fixtures/exceptions.sample.json`. Only currently active or future exceptions; no `reported_by`.
```json
{ "corridor": "corridor-x", "generated_at": "2026-12-16T09:30:00Z",
  "exceptions": [ { "id": 1, "hospital_id": "H002", "capability": "ct",
    "from_ts": "2026-12-16T00:00:00Z", "until_ts": "2026-12-17T00:00:00Z", "note": "CT under maintenance" } ] }
```

### POST `/nearby`  (online fallback outside the corridor; rate limited)
Request `{ "lat": 12.95, "lon": 80.06 }`.
Response `200`: same `cands` shape as a pack point, plus the hospitals referenced.
```json
{ "cands": [["H001", 1320, 18400]],
  "hospitals": { "H001": { "...Hospital as in pack..." } },
  "h2h": { "H002": { "H001": [1500, 24000] } },
  "data_date": "2026-12-16", "rules_version": "0.1-demo" }
```
The client then runs the same `select()` locally. Errors: `422 OUT_OF_COVERAGE`, `503 ROUTING_UNAVAILABLE`. Coordinates are not stored or logged.

### POST `/events`  (anonymous case log, batched, idempotent)
```json
{ "case_id": "3f0c7e2e-6e0b-4b8e-9d62-9f2b8a1c0a11",
  "pack_version": "2026.12.1", "rules_version": "0.1-demo",
  "events": [
    { "seq": 1, "ts": "2026-12-16T10:00:01Z", "type": "session_start", "payload": { "lang": "ta" } },
    { "seq": 2, "ts": "2026-12-16T10:00:03Z", "type": "location_fixed", "payload": { "point_id": "P0420F", "accuracy_bucket": "lt50" } },
    { "seq": 3, "ts": "2026-12-16T10:00:09Z", "type": "answer", "payload": { "q": "Q1", "value": "one" } }
  ] }
```
Response `202 { "accepted": 3, "duplicates": 0 }`. Max 100 events per call.

| Event `type` | Payload |
|---|---|
| `session_start` | `{ lang }` |
| `lang_change` | `{ lang }` |
| `location_fixed` | `{ point_id, accuracy_bucket: "lt50"\|"lt200"\|"lt500" }` |
| `location_manual` | `{ point_id }` |
| `off_coverage` | `{}` |
| `gps_denied` | `{}` |
| `answer` | `{ q: "Q1"\|"Q2"\|"Q3"\|"Q4"\|"Q5", value: string \| string[] }` |
| `result` | `{ colour, reasons: string[], reason, plan: string[], alternatives: string[], skipped: string[] }` |
| `tap_call_108`, `tap_call_112` | `{ screen }` |
| `tap_navigate`, `tap_call_hospital` | `{ hospital_id }` |
| `handover_view` | `{}` |
| `override_108` | `{ hospital_id: string \| null }` |
| `decision_ms` | `{ ms }` (performance, NFR-02) |

Forbidden payload keys (rejected with `PRIVACY_REJECTED`): `lat`, `lon`, `latitude`, `longitude`, `name`, `phone`, `email`, `photo`.

### POST `/alerts/mock`
Stores a **mock** pre-arrival alert; nothing is sent to any hospital.
```json
{ "case_id": "3f0c7e2e-...", "hospital_id": "H001", "colour": "red",
  "signs": ["T07"], "casualties": "one", "eta_min": 22, "plan": ["H002","H001"] }
```
Response `201 { "alert_id": 12, "status": "MOCK_NOT_SENT", "created_at": "2026-12-16T10:00:40Z" }`. The UI must always display "MOCK: not sent to any hospital".

## 4. Dashboard endpoints (public if `GAPS_PUBLIC=true`, else admin)

### GET `/gaps?corridor=&category=&period=&dir=`
`dir` optional (`F`, `R`; default both). Fixture: `fixtures/gaps.sample.geojson`. Response is a GeoJSON `FeatureCollection` with extra members:
```json
{ "type": "FeatureCollection",
  "summary": { "corridor": "corridor-x", "category": "red", "period": "day", "total_km": 200,
    "km_with_gap": 198, "median_gap_min": 12.4, "worst_gap_min": 41.0,
    "km_over_10": 120, "km_over_20": 64, "km_over_30": 21 },
  "meta": { "run_id": "...", "pack_version": "2026.12.1", "rules_version": "0.1-demo",
    "osm_date": "2026-12-01", "synthetic": false,
    "assumptions": { "speed_day": 1.0, "speed_night": 1.0, "stabilise_min": [30, 120] } },
  "features": [ { "type": "Feature",
    "geometry": { "type": "LineString", "coordinates": [[80.065, 12.945], [80.064, 12.947]] },
    "properties": { "point_id": "P0420F", "km": 42.0, "dir": "F", "category": "red", "period": "day",
      "gap_min": 17.0, "emergency_id": "H003", "emergency_min": 5.0,
      "suitable_id": "H001", "suitable_min": 22.0, "black_spot": null } } ] }
```
Each feature is the 1 km segment starting at `km`. `gap_min` is `null` when no suitable hospital exists (render grey, "no suitable hospital found"). `synthetic: true` must be shown on the dashboard as a banner.

### GET `/gaps/stretches?corridor=&category=&period=&min_gap=10&dir=`
Contiguous kilometres with `gap_min >= min_gap`, sorted by `max_gap_min` desc. Response:
```json
{ "min_gap": 10, "stretches": [
  { "dir": "F", "km_from": 78.0, "km_to": 86.0, "length_km": 8, "max_gap_min": 35.0, "mean_gap_min": 28.4 } ] }
```

### POST `/whatif`
```json
{ "corridor": "corridor-x", "category": "red", "period": "day",
  "stabilise_min": 30,
  "changes": [ { "hospital_id": "H004", "set_level": 1 },
               { "hospital_id": "H002", "restore_capability": "ct" } ],
  "include_geojson": false }
```
Computed from the stored `travel` table (no OSRM call). Response:
```json
{ "base": { "...summary as in /gaps..." }, "scenario": { "...summary..." },
  "delta": { "km_improved": 18, "median_gap_delta_min": -3.5, "worst_gap_delta_min": -12.0, "total_minutes_saved": 410.0 },
  "geojson": null }
```
`km_improved` counts kilometres whose gap decreased. Negative deltas mean improvement. Only `set_level` (1|2|3) and `restore_capability` are supported in the prototype.

### GET `/cards?corridor=&category=&period=&format=csv|pdf`
Destination cards, one row per 1 km point and direction. `format=csv` returns `text/csv` with `Content-Disposition: attachment`. `format=pdf` (Tier B) returns `application/pdf`.
CSV columns, in order:
`corridor,direction,km_from,km_to,category,period,destination_1,level_1,ownership_1,minutes_1,km_1,destination_2,minutes_2,reason,alt_1,alt_2,verification,data_date,rules_version,pack_version,demo`

## 5. Admin endpoints (Bearer token)

### POST `/auth/login`
`{ "username": "admin", "password": "…" }` → `200 { "access_token": "<jwt>", "token_type": "bearer", "expires_in": 28800, "role": "admin" }`. `401` on failure.

### Hospitals
- `GET /admin/hospitals?corridor=&q=&limit=&offset=` → `{ "items": [Hospital+designations], "total": n }`
- `POST /admin/hospitals` body: `HospitalInput` (below) → `201 { "id": "H010" }`. `coords_checked` can only be set to 1 with `checked_by` supplied (audit-logged).
- `PATCH /admin/hospitals/{id}` partial body → `200` updated hospital.

### Exceptions (FR-36)
- `GET /admin/exceptions?active=true`
- `POST /admin/exceptions` `{ "hospital_id": "H002", "capability": "ct", "from_ts": "...", "until_ts": "...", "note": "...", "reported_by": "control room" }` → `201 { "id": 7 }`. `until_ts` is required and must be after `from_ts`. Side effect: regenerates the public `exceptions.json` immediately.
- `DELETE /admin/exceptions/{id}` → `204` (also regenerates).

### Outcomes and reports (Tier C)
- `POST /admin/outcomes` `{ hospital_id, capability, accepted, reason, occurred_on }` → `201`
- `POST /admin/reports` `{ district, month: "YYYY-MM", transfers }` → `201`

### Rules (FR-39)
- `GET /admin/rules` → `{ items: [{ version, status, approved_by, approved_on }] }`
- `GET /admin/rules/{version}` → full rule body
- `POST /admin/rules/{version}/approve` (role `reviewer`) `{ "approver_name": "Dr …" }` → `200`; sets `status=approved`, `approved_on=today`.

### Packs (FR-41)
- `GET /admin/packs?corridor=` → list of releases with `is_current`
- `POST /admin/packs/publish` `{ "corridor": "corridor-x", "version": "2026.12.1" }` → `200 manifest`. `409 CONFLICT` if `demo=false` and rule set is not approved, or SHA-256 mismatch.
- `POST /admin/packs/rollback` `{ "corridor": "corridor-x", "to_version": "2026.11.3" }` → `200 manifest`

### Case log and mock alerts (FR-24, FR-25)
- `GET /admin/cases?limit=&offset=` → `{ items: [{ case_id, started_at, last_event_at, event_count, colour }], total }`
- `GET /admin/cases/{case_id}` → `{ case_id, pack_version, rules_version, events: [{ seq, ts, type, payload }] }`
- `GET /admin/alerts?limit=&offset=` → `{ items: [{ id, case_id, hospital_id, colour, status, created_at, payload }], total }`

## 6. Engine interface (TypeScript, `packages/engine`)

Not HTTP, but frozen like an API because helper (M4) depends on M1 and M2's code.

```ts
triage(answers: Answers): TriageResult
select(input: SelectInput): SelectResult
snapToPoint(pack: Pack, pos: {lat:number; lon:number; accuracy_m:number}, heading?: number|null): SnapResult
currentPeriod(pack: Pack, nowLocal: Date): 'day' | 'night'
```
All functions are pure and synchronous. Vectors: `contracts/vectors/triage.json` (answers → `{colour?, next?, reasons}`) and `select.json` (point + colour + exceptions + now → `{plan, alternatives, reason, skipped}`).

## 7. TypeScript types (`contracts/api.types.ts`)

```ts
// ---- enums ----
export type Colour = 'red' | 'yellow' | 'green';
export type Period = 'day' | 'night';
export type Dir = 'F' | 'R';
export type Capability = 'emergency' | 'surgery' | 'ct' | 'blood';
export type Ownership = 'gov' | 'private';
export type Verification = 'designated_not_verified' | 'verified_recent' | 'stale';
export type SelectReason =
  | 'L1_WITHIN_RANGE' | 'STABILISE_FIRST' | 'L1_NO_NEARER_OPTION'
  | 'NO_L1_FOUND' | 'PREFERRED' | 'NONE';

// ---- data pack ----
export interface LocalizedText { en: string; ta: string }

export interface PackHospital {
  name: LocalizedText;
  lat: number; lon: number;
  level: 1 | 2 | 3;
  ownership: Ownership;
  phone: string | null;            // only verified numbers
  is_emergency: boolean;
  verification: Verification;
  source: string;
  source_date: string;             // YYYY-MM-DD
}

export type Cand = [hospitalId: string, baseSeconds: number, metres: number];

export interface PackPoint {
  id: string;                      // 'P0420F'
  km: number; dir: Dir;
  lat: number; lon: number;
  cands: Cand[];
}

export interface Rules {
  version: string;
  status: 'draft' | 'approved';
  approved_by: string | null;
  approved_on: string | null;
  thresholds: { red_l1_max_km: number; off_corridor_m: number; gps_max_error_m: number; stale_data_days: number };
  triage: { tiles: string[] };
  destination: {
    red:    { definitive_level: 1; stabilise_levels: (2 | 3)[] };
    yellow: { prefer: { ownership: Ownership; levels: (1 | 2 | 3)[] } };
    green:  { prefer: { ownership: Ownership; levels: (1 | 2 | 3)[] } };
  };
  required_capabilities: Record<Colour, Capability[]>;
}

export interface Pack {
  pack_id: string; version: string; demo: boolean; synthetic?: boolean;
  built_at: string; osm_date: string; rules_version: string;
  corridor: { id: string; name: string; highway: string; km_min: number; km_max: number;
              dir_labels: Record<Dir, LocalizedText> };
  rules: Rules;
  speed: { day: number; night: number; night_from: string; night_to: string };
  hospitals: Record<string, PackHospital>;
  points: PackPoint[];
  h2h: Record<string, Record<string, [seconds: number, metres: number]>>;
}

export interface Manifest {
  pack_id: string; version: string; sha256: string; size_bytes: number;
  built_at: string; demo: boolean; rules_version: string; pack_url: string;
}

export interface ApiException {
  id: number; hospital_id: string; capability: Capability;
  from_ts: string; until_ts: string; note?: string | null;
}
export interface ExceptionsFile { corridor: string; generated_at: string; exceptions: ApiException[] }

// ---- engine ----
export interface Answers {
  casualties?: 'one' | 'two' | 'three_plus' | 'unsure';
  awake?: 'yes' | 'no' | 'unsure';
  breathing?: 'yes' | 'no' | 'unsure';
  signs?: string[];                // tile ids T01..T11; [] means "None of these"
  canWalk?: 'yes' | 'no' | 'unsure';
}
export interface TriageResult { colour?: Colour; next?: 'Q1' | 'Q2' | 'Q3' | 'Q4' | 'Q5'; reasons: string[] }

export interface SelectInput {
  colour: Colour; point: PackPoint; pack: Pick<Pack, 'hospitals' | 'rules' | 'speed' | 'h2h'>;
  exceptions: ApiException[]; now: string; period: Period;
}
export interface PlanLeg { hospital_id: string; seconds: number; metres: number; from: string | null }
export interface SkippedHospital { hospital_id: string; capability: Capability; until_ts: string }
export interface SelectResult {
  plan: PlanLeg[]; alternatives: string[]; reason: SelectReason; skipped: SkippedHospital[];
}
export interface SnapResult {
  status: 'fixed' | 'off_coverage' | 'need_manual';
  point?: PackPoint; distance_m?: number; ambiguous_direction?: boolean;
}

// ---- events and alerts ----
export type EventType =
  | 'session_start' | 'lang_change' | 'location_fixed' | 'location_manual' | 'off_coverage'
  | 'gps_denied' | 'answer' | 'result' | 'tap_call_108' | 'tap_call_112' | 'tap_navigate'
  | 'tap_call_hospital' | 'handover_view' | 'override_108' | 'decision_ms';
export interface CaseEvent { seq: number; ts: string; type: EventType; payload: Record<string, unknown> }
export interface EventsRequest { case_id: string; pack_version: string; rules_version: string; events: CaseEvent[] }
export interface MockAlertRequest {
  case_id: string; hospital_id: string; colour: Colour; signs: string[];
  casualties: Answers['casualties']; eta_min: number; plan: string[];
}
export interface MockAlertResponse { alert_id: number; status: 'MOCK_NOT_SENT'; created_at: string }

// ---- dashboard ----
export interface GapSummary {
  corridor: string; category: Colour; period: Period; total_km: number; km_with_gap: number;
  median_gap_min: number; worst_gap_min: number; km_over_10: number; km_over_20: number; km_over_30: number;
}
export interface GapProperties {
  point_id: string; km: number; dir: Dir; category: Colour; period: Period;
  gap_min: number | null; emergency_id: string; emergency_min: number;
  suitable_id: string | null; suitable_min: number | null; black_spot: string | null;
}
export interface GapFeature {
  type: 'Feature'; geometry: { type: 'LineString'; coordinates: [number, number][] }; properties: GapProperties;
}
export interface GapCollection {
  type: 'FeatureCollection'; summary: GapSummary;
  meta: { run_id: string; pack_version: string; rules_version: string; osm_date: string;
          synthetic: boolean; assumptions: { speed_day: number; speed_night: number; stabilise_min: number[] } };
  features: GapFeature[];
}
export interface Stretch { dir: Dir; km_from: number; km_to: number; length_km: number; max_gap_min: number; mean_gap_min: number }
export interface WhatIfChange { hospital_id: string; set_level?: 1 | 2 | 3; restore_capability?: Capability }
export interface WhatIfRequest {
  corridor: string; category: Colour; period: Period; stabilise_min?: 30 | 120;
  changes: WhatIfChange[]; include_geojson?: boolean;
}
export interface WhatIfResponse {
  base: GapSummary; scenario: GapSummary;
  delta: { km_improved: number; median_gap_delta_min: number; worst_gap_delta_min: number; total_minutes_saved: number };
  geojson: GapCollection | null;
}

// ---- admin ----
export interface HospitalInput {
  name_en: string; name_ta?: string; lat: number; lon: number; address?: string;
  ownership: Ownership; phone?: string; phone_verified?: boolean; is_emergency?: boolean;
  designations: { scheme: 'TAEI' | 'NK48'; level: 1 | 2 | 3; order_ref?: string; effective_on?: string }[];
  source: { name: string; url?: string; retrieved_on: string };
  coords_checked?: boolean; checked_by?: string;
}
export interface Paged<T> { items: T[]; total: number }
export interface ApiError { error: { code: string; message: string; details?: Record<string, unknown> } }
```

## 8. Change process

1. Anyone needing a contract change opens a PR touching `docs/05_API_CONTRACT.md` **and** `contracts/` together, tagged `contract-change`.
2. All four members approve (a thumbs-up is enough). Bump the minor version in the header.
3. The author updates fixtures and vectors in the same PR so no one's mocks go stale.
4. Additive changes (new optional field, new endpoint) are non-breaking. Renames or removals need a heads-up in the team chat first.
