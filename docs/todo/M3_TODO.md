# M3: Backend, admin, platform

**You own:** `api/`, `db/`, `scripts/`, `.github/`, `docker-compose.yml`, `Dockerfile`, `pyproject.toml`, `web/dashboard/src/features/cards` and `features/admin` plus the Login/Cases/Admin/Cards pages.
**You never touch:** `pipeline/` (M1/M2), the helper app (M4), engine code.

## Start here
- `api/main.py` runs with `/v1/health`. Route files in `api/routes/` are stubs.
- `db/schema.sql` is validated; `scripts/seed.py` creates the DB and installs the sample pack.
- Full contract: `docs/05_API_CONTRACT.md`. Fixtures to serve: `contracts/fixtures/*`.

## D0 (unblocks everyone, finish first)
- [ ] **M3-01** Create the GitHub repo, push this skeleton, set real usernames in `CODEOWNERS`, branch protection, CI green on an empty PR. Check the `pnpm` and `pytest` jobs pass.
- [ ] Add a `.github` label `contract-change` and issue labels M1..M4.
- [ ] Make sure every member can run the Quick start.

## D1
- [ ] **M3-02** Finish `scripts/seed.py`: insert source, 4 sample hospitals (from `pack.sample.json`), corridor, `rule_set 0.1-demo`, admin + reviewer users (bcrypt, passwords from `.env`), `pack_release` row for the sample pack marked current. `api/db.py`: connection with `PRAGMA foreign_keys=ON`, WAL, migration runner for `api/migrations/*.sql`.
- [ ] Global error handler returning `{"error":{"code","message","details"}}` (contract section 1).
- [ ] **M3-03** `routes/packs.py`: `GET /v1/packs/{corridor}/manifest`, `GET /v1/packs/{corridor}/{version}` (immutable cache header), `GET /v1/exceptions/{corridor}`; exceptions file regenerates whenever an exception changes.
- [ ] **M3-04** `routes/events.py` (batch, idempotent on `(case_id, seq)`, reject payload keys `lat/lon/name/phone/...` with `PRIVACY_REJECTED`) and `routes/alerts.py` (`/alerts/mock` always `MOCK_NOT_SENT`).
- [ ] Tell M4 on D1 end that `/packs`, `/exceptions`, `/events`, `/alerts/mock` are live locally.

## D2
- [ ] **M3-05** `auth.py` + `routes/admin.py`: login (JWT, roles), hospitals, exceptions (expiry mandatory; create/delete regenerate exceptions file), rules approve (reviewer only), packs publish/rollback (409 for non-demo with draft rules or hash mismatch), cases, alerts, audit log.
- [ ] **M3-06** `routes/gaps.py`: `/gaps`, `/gaps/stretches`, `/whatif` reading M2's `gap_result`/functions; `GAPS_PUBLIC` switch. Until M2 delivers, serve `gaps.sample.geojson` from seed data.
- [ ] **M3-07** `routes/cards.py`: CSV with the exact column order in the contract (PDF is Tier B via reportlab).
- [ ] Contract tests (`tests/python/`): every route's response validates against the documented shape.

## D3
- [ ] **M3-08** Dashboard pages with M4's design tokens: Login, Admin (exception form with expiry, hospital table, rules approval), Cases (case log + mock alerts), Cards (table + CSV download).
- [ ] **M3-10a** Deploy: server with HTTPS (Caddy or nginx), static hosting for helper and dashboard, API behind the proxy. Public URL works on a phone.
- [ ] **M3-09 (Tier B)** `/nearby` fallback via OSRM; no coordinates in logs.
- [ ] Rehearse the demo step: admin marks CT unavailable → helper suggestion changes with the reason.

## D4
- [ ] Rate limits on public POST routes (60/min/IP); CSP; check `case_event` has no lat/lon.
- [ ] **M3-10b** `scripts/export_openapi.py` → `contracts/openapi.json`; CI fails on drift from the contract.
- [ ] Daily SQLite + packs backup; runbook in `docs/runbook.md`: publish, rollback, record an exception, take the app offline.

## D5
- [ ] Final deploy, rollback rehearsal, check HTTPS and CORS on the real phone.

## Done when
Admin creates an exception and `GET /v1/exceptions/corridor-x` changes within 1 s; `/events` rejects any lat/lon payload; every contract example returns the documented shape; CI is green; a public URL works on a phone.

## Do not
Log request bodies of `/nearby`. Store raw GPS. Skip expiry on exceptions. Let a non-demo pack publish with a draft rule set. Change response field names without a `contract-change` PR.
