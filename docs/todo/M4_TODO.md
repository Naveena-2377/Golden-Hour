# M4: Frontend (helper PWA + gap map)

**You own:** `web/helper/`, `web/dashboard/` (except `features/cards`, `features/admin`, which M3 builds), `tests/e2e/`, root `package.json` / `pnpm-workspace.yaml`.
**You never touch:** engine algorithms (import them from `engine`), `api/`, `pipeline/`.

## Start here
- `web/helper/src/main.tsx` imports `triage` from `engine` and loads the bundled sample pack; it builds and runs. Replace it with the real app.
- Engine API (frozen): `triage(answers)`, `select({colour, point, pack, exceptions, now, period})`, `snapToPoint(pack, {lat, lon, accuracy_m}, heading)`, `currentPeriod(pack, date)`. Types: `contracts/api.types.ts`.
- Test data: `web/helper/public/packs/corridor-x.json` (synthetic), `exceptions.json`, `contracts/fixtures/gaps.sample.geojson`.
- UX rules: `docs/01_PRD.md` section 15. Screens: `docs/02_ARCHITECTURE.md` section 9.5 and the PRD journeys.

## D0
- [ ] **M4-01a** Check `pnpm install` and `pnpm --filter helper dev` work for the whole team; fix workspace problems.

## D1
- [ ] **M4-01b** Design tokens in `web/helper/src/styles/tokens.css`: spacing scale, one body size and one heading size, one accent, focus ring, high-contrast Red/Yellow/Green **plus** icon shapes and text labels, 48 px minimum targets. Real fonts: system stack for English, subset Noto Sans Tamil for Tamil.
- [ ] Send M1 your i18n key list by D1 noon.
- [ ] **M4-02** State machine in `app/App.tsx` with `useReducer`: HOME, ASKING, RESULT, HANDOVER, KM_ENTRY, OFF_COVERAGE (+ parallel location state). `components/EmergencyBar` (fixed `tel:108`, `tel:112`) on every screen. DEMO banner. Scene-safety text (FR-03).
- [ ] **M4-03** Question screens Q1-Q5: one question per screen, full-width buttons at the bottom, tile grid with icons for Q4, Back clears later answers, wired to `triage()`. Stop at Red.
- [ ] End D1: complete flow works offline from the sample pack.

## D2
- [ ] **M4-04** Location: `geo/gps.ts` (watch, accuracy, 10 s timeout), start GPS when Start is tapped while questions run; KM entry fallback (highway km + direction); off-coverage screen (keeps 108/112; never guess).
- [ ] **M4-05** Result screen order: 108 button, urgency (colour + word + icon), hospital card (level, gov/private, minutes, km, reason, "Designated, not currently verified", data date), staged plan (first hospital then Level 1), up to 2 alternatives, skipped-hospital reasons. "Call 108" screen when `reason = NONE`. Test all 7 vectors visually.
- [ ] **M4-06** Actions: navigate (`https://www.google.com/maps/dir/?api=1&destination=lat,lon`), call hospital (only when `phone` present), handover card (signs, count, time, location, hospital), mock pre-arrival alert (`POST /alerts/mock`, label "MOCK: not sent to any hospital").
- [ ] **M4-07** `store/packStore.ts`: fetch manifest (3 s timeout), fetch pack, verify SHA-256 (`crypto.subtle`), atomic swap in Cache/IndexedDB, keep previous good pack on failure, stale warning (`stale_data_days`). `store/eventQueue.ts` (IndexedDB queue; send `POST /events` in batches; never include lat/lon). Service worker via `vite-plugin-pwa`.

## D3
- [ ] **M4-08** i18n: language switch on every screen without losing answers; read strings from `config/i18n`; test Tamil at 320 px.
- [ ] **M4-09** Dashboard map (`features/gapmap`): Leaflet + OSM tiles, 1 km segments coloured by `gap_min` (legend with numbers, not just colour), filters (category, day/night, direction), summary panel (affected km, median, worst, km over 10/20/30), worst stretches list (`/gaps/stretches`), synthetic-data banner. Use `src/api/mocks` until M3's `/gaps` is live.
- [ ] Integrate real pack and real gaps once M2/M3 deliver (D2 end).

## D4
- [ ] **M4-12** Playwright tests in `tests/e2e/`: flight-mode flow after first load, GPS denied → km entry, off corridor, Tamil toggle, 108/112 present on every screen. M1 helps.
- [ ] **M4-11** Report numbers: decision time (log `decision_ms`), bundle size gzip (<200 KB), Lighthouse accessibility, slow-3G load, 320 px, contrast.
- [ ] **M4-10 (Tier B)** What-if UI (`features/whatif`): choose hospital, `set_level` or `restore_capability`, show before/after.
- [ ] Optional (B): handover notes (FR-17), "108 told me another hospital" (FR-21), call-taker mode (FR-23).

## D5
- [ ] Demo polish, printable QR for the helper URL, test on a real Android phone in flight mode, rehearse the 3-minute demo script (PRD section 17).

## Done when
A phone in flight mode, after one load, takes a tester from Start to a correct suggestion from a simulated GPS point; 108/112 on every screen; language toggle keeps answers; dashboard shows affected km, median and worst gap; no console errors; e2e tests pass in CI.

## Do not
Write your own triage or selection logic (use `engine`). Use colour alone to signal urgency. Hide the verification warning or data date. Remove the DEMO banner. Send or store raw GPS. Use localStorage for case logs (use IndexedDB). Add runtime libraries to the helper without agreeing first (size budget).
