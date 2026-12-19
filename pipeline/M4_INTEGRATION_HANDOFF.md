# M2 to M4 Integration Handoff (Task 20, M2 side)

The frozen engine interfaces in `contracts/api.types.ts` are unchanged. M4
imports the pure TypeScript engine from `packages/engine` (`select`,
`snapToPoint`, `currentPeriod`, `triage`, `splitByException`,
`SelectionInputError`); M4 must not duplicate selection/snapping logic. The
bundled pack and all fixtures remain **synthetic**; modelled travel times are
baseline estimates, not measured times, and a designation is not a claim of
current availability.

## Hardened engine entry points

### `select({ colour, point, pack, exceptions, now, period })`

Source: `packages/engine/src/select.ts` (mirrors `pipeline/select.py`).
Pure/deterministic, no I/O or clock access, never mutates inputs.

- Validates colour/point/pack/period/exceptions/timestamps and finite numeric
  values; malformed input throws `SelectionInputError` with an actionable
  message (never silently guesses).
- Applies the period multiplier once to first-leg candidate base seconds and
  once to any required hospital-to-hospital second-leg seconds using
  round-half-away; never applies it twice.
- Candidate ordering is seconds ascending, then government ownership, level,
  id. Red uses definitive Level 1 + stabilise levels from rules; Yellow/Green
  use preferred ownership/level rules; thresholds/capabilities come from the
  pack.
- Active exception interval is `[from_ts, until_ts)`; active capability
  exceptions move a candidate into `skipped` with `hospital_id`, `capability`,
  `until_ts` (expired exceptions are ignored). Required second-leg h2h route
  missing/invalid throws `SelectionInputError` instead of fabricating a route.
  Normal no-eligible cases return contractual `reason` values (`NONE`,
  `NO_L1_FOUND`, `L1_NO_NEARER_OPTION`, etc.) with the best valid plan or
  empty plan.
- Speed multiplier placeholders are `1.0` in the sample pack and are labelled
  assumptions; calibration is blocked on M1 road-leg observations.

### `snapToPoint(pack, { lat, lon, accuracy_m }, heading?)`

Source: `packages/engine/src/snap.ts`. Pure/deterministic, no DOM/network/clock.

- `accuracy_m > pack.rules.thresholds.gps_max_error_m` returns
  `{ status: 'need_manual' }` (poor GPS accuracy -> manual fallback).
- No points or nearest point farther than `off_corridor_m` returns
  `{ status: 'off_coverage', distance_m? }` (off-corridor locations are never
  assigned guessed routes).
- When heading is reliable and moving, heading is resolved against the local
  corridor tangent to choose `F` or `R`; if the chosen direction has no
  supported point within corridor tolerance the result is `need_manual`
  (never substitutes the opposite carriageway).
- When heading is absent/ambiguous at a km where both `F` and `R` points exist,
  returns the deterministic nearest point with `ambiguous_direction: true`.
  M4 should compare `select()` suggestions for both directions and ask only
  if they differ; M4 should pass heading only when reliable+moving.
- Invalid pack/position/heading types throw `SelectionInputError`; valid
  location uncertainty never throws.

### `currentPeriod(pack, nowLocal)`

Source: `packages/engine/src/snap.ts`. Night interval is
`[night_from, night_to)`; supports intervals crossing midnight; equal
endpoints mean day; malformed pack speed config or invalid `Date` throws
`SelectionInputError`. Use local device clock for `nowLocal`.

### `triage(answers)` and `splitByException(...)`

Pure/deterministic from `contracts`/rules; see existing engine tests and
`contracts/vectors/select.json`.

## Contract failure behavior summary

| Situation | Engine behavior | M4 action |
| --- | --- | --- |
| Invalid caller data (bad type/number/timestamp/exception/route/multiplier) | throws `SelectionInputError` | Show safe error/manual fallback; log no raw GPS/PII. |
| Missing/invalid h2h route required for staged plan | throws `SelectionInputError` | Use direct/fallback or manual message; never invent second leg. |
| No eligible candidate | `select()` returns `plan: []`, contractual `reason` (often `NONE`) | Show call 108/112 screen; do not claim a hospital. |
| Poor GPS accuracy | `snapToPoint()` returns `need_manual` | Ask for highway km + direction manual entry. |
| Off corridor | `snapToPoint()` returns `off_coverage` | Show off-coverage screen with 108/112; no guessed routes. |
| Direction ambiguous / missing heading with both F/R | `ambiguous_direction: true` | Compare F/R select suggestions; ask carriageway only if different. |
| Expired exception | ignored by `select()` | Refresh exception list from `/v1/exceptions` after updates. |
| Corrupted/mismatched pack download | M2 pack `validate()` rejects contract/hash/size mismatches; M4 verifies SHA-256 + size against manifest before swapping | Keep previous good pack; surface stale/warning; never partially swap. |
| Draft rules / non-demo publish | `publish()` refuses; pack remains `demo` | Keep DEMO banner and synthetic/verification warnings visible. |

## Offline pack expectations

- Pack JSON includes corridor metadata, rules, speed placeholders/night
  window, hospitals, demand points and h2h routes; manifest provides
  `sha256`, `size_bytes`, `version`, `built_at`, `demo`, `rules_version`,
  `pack_url`.
- M4 loads one generated pack with the engine locally; after initial load the
  helper must work offline (engine is pure JS/TS, no network/DOM).
- Pack raw and gzip budgets are both < 500,000 bytes; generated packs are
  immutable per version and manifest is updated atomically on publish/rollback.
- Keep verification labels (`designated_not_verified`, source/date) and DEMO
  banner visible; do not present modelled minutes as observed or designation as
  availability.

## Expected synthetic integration outputs

`tests/python/test_speed_assumptions.py` and
`packages/engine/test/m4.handoff.test.ts` together pin these handoff
expectations for the sample pack:

- `red/P0420F/day` -> `L1_WITHIN_RANGE`, plan `H001` 1320 s/18400 m,
  alternatives `["H003","H002"]`, skipped `[]`.
- `red/P0800F/day` with active `H002` CT exception ->
  `STABILISE_FIRST`, plan `H004` 900 s/11000 m then `H001` 1200 s/21000 m,
  skipped `H002` with expiry, alternatives `["H003"]`; with expired exception
  the exception is ignored and `H002` is eligible again.
- `night_multiplier_1_5` on `P0420F` -> plan `H001` 1980 s (`speed.night=1.5`).
- `currentPeriod` boundaries: 19:59 local `day`, 20:00 `night`, 05:59
  `night`, 06:00 `day`; equal endpoints always `day`.
- `snapToPoint` exact on-corridor point -> `fixed`; accuracy > 500 m ->
  `need_manual`; far off-corridor -> `off_coverage`; ambiguous F/R without
  heading -> `fixed` with `ambiguous_direction: true`.

## M2-side verification and blocked items

- `pnpm --filter engine test` -> 7 test files / 270 tests passed before this
  handoff test; `pnpm --filter engine typecheck` -> exit 0 (Node 24.22.3,
  Vitest 1.6.1).
- Python/TypeScript parity vectors and edge cases are in
  `tests/python/test_select_parity_cases.py`,
  `packages/engine/test/select.parity.test.ts` and
  `packages/engine/test/select.edge.test.ts`.
- M4-owned app screens, IndexedDB/caching, offline service worker, GPS watch
  integration, device latency (`<100 ms` on low-cost Android phone) and M4
  UI verification remain M4-owned/blocked.
