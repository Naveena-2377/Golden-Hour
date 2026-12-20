# Golden Hour 2.0 — Deployment and local run (prototype)

Status: prototype. This document covers local development and a single-host trial. It is not a production runbook. The build is not deployed to any production hosting, has no authentication and has no clinical approval. Read `08_SECURITY.md` first.

## 1. What is not deployed

- No user authentication or authorisation. Anyone who can reach the API can call it.
- No production hosting, no managed database, no monitoring or alerting.
- No clinical approval. Assessment rules are demo rules labelled MOCK RULE, NOT CLINICAL.
- No real emergency dispatch. Call 108 is a simulation in the app. No EMS or hospital system is connected.
- TLS is not terminated by the app. Any non-local use needs a reverse proxy (section 5).

## 2. Local development

Requirements: Python 3.11 or newer, Node.js with pnpm (for the helper PWA).

```bash
# from the repository root (Git Bash on Windows: .venv/Scripts/...)
python -m venv .venv
.venv/Scripts/python.exe -m pip install -e ".[dev]"

# copy the template; put keys only in .env (never commit it)
cp .env.example .env

# API (mock mode works with the defaults, no keys needed)
.venv/Scripts/python.exe -m uvicorn api.main:app --reload --port 8000

# helper PWA (package at web/helper, dev port 5173 matches the default CORS_ORIGINS)
cd web/helper && pnpm install && pnpm dev
```

Health check: `curl http://localhost:8000/v2/health`. It reports dependency states only.

Tests and lint:

```bash
PYTHONPATH=. ./.venv/Scripts/python.exe -m pytest tests/api_v2 -q -p no:cacheprovider
./.venv/Scripts/ruff.exe check api/v2/security.py tests/api_v2/test_security.py
```

## 3. Mock mode (default)

`.env.example` ships with `SERVICE_MODE=mock`, `DEMO_MODE=true`, and both `ENABLE_REAL_LLM` and `ENABLE_REAL_VOICE` set to `false`. In mock mode:

- No provider key and no `DATABASE_URL` is required. Services use the synthetic mock layer in `core_v2`.
- Every health dependency reports `mock`.
- Outputs carry the demo dataset label. Do not present them as real hospital data.

## 4. Real mode prerequisites

Real mode is `SERVICE_MODE=real`. `validate_startup` (in `api/v2/security.py`) refuses to start unless all of the following hold. Each message names the variable, never its value.

| Requirement | Variable | Notes |
|---|---|---|
| Database path | `DATABASE_URL` | SQLite URL, for example `sqlite:///data/out/golden-v2.db` |
| Routing service | `OSRM_URL` | http or https, not a placeholder. See section 7 |
| No wildcard CORS | `CORS_ORIGINS` | must not contain `*` |
| No demo with real adapters | `DEMO_MODE` | `DEMO_MODE=true` with `ENABLE_REAL_LLM` or `ENABLE_REAL_VOICE` is refused unless `ALLOW_UNSAFE_DEMO_WITH_REAL=true` is set (logged override; do not use outside a test) |
| Provider key, when its adapter is on | `ANTHROPIC_API_KEY` (if `ENABLE_REAL_LLM=true`), `SARVAM_API_KEY` (if `ENABLE_REAL_VOICE=true`) | a placeholder or a value under 16 characters is refused |

Keys are server-side only. They must never be placed in a `VITE_` variable or any file served to the browser.

## 5. HTTPS and WSS (required outside localhost)

The app serves plain HTTP and WebSocket. It does not terminate TLS. For any shared or networked use:

- Put a reverse proxy in front (Caddy or nginx). It terminates HTTPS and proxies WSS for `/v2/ws/voice` with the upgrade headers.
- Bind the app to `127.0.0.1` or to the Docker network only. Do not publish port 8000 directly.
- Run uvicorn with `--proxy-headers --forwarded-allow-ips=<proxy address>` if you need the real client IP for the rate limit. Without it, all clients share the proxy address in the rate-limit bucket. Set forwarded-allow-ips only to the proxy address, never to `*`.
- `docker-compose.yml` does not publish port 8000. The `api` service is `expose`d on the compose network only. A
  networked trial needs a TLS reverse proxy service on that network (or a proxy on the host) that forwards to
  `api:8000`. Example Caddy site for the proxy (replace the host name; Caddy obtains the certificate):

  ```
  golden.example.test {
      reverse_proxy api:8000
  }
  ```

  Caddy forwards WebSocket upgrades for `/v2/ws/voice` without extra configuration. For nginx, add the
  `Upgrade` and `Connection` headers on that location.
- Proxy headers: uvicorn does not trust `X-Forwarded-For` by default. Add
  `--proxy-headers --forwarded-allow-ips=<proxy address>` to the uvicorn command in the proxied deployment.
  The rate limit is per client IP, so without this every user shares the proxy's bucket.

## 6. Database volume and read-only assets

- The active database is the SQLite file in `DATABASE_URL`, by default `data/out/golden-v2.db`. Its folder must be writable by the API user. Keep backups outside the repository.
- The published release folder `data/statewide/releases/<dataset_version>/` is read-only input. The API serves only files listed in its manifest, with hash checks. Compose mounts it read-only (`./data/statewide/releases:/app/data/statewide/releases:ro`). The active database is in the named volume `golden-db` mounted at `/app/data/out`.
- `GET /v2/dataset/manifest` in mock mode reads `DATASET_DIR/<DATASET_VERSION>/manifest.json` when that file exists (default folder `data/statewide/releases`; a relative `DATASET_DIR` is resolved from the repository root). The release manifest is converted to the contract shape by `api/v2/release_manifest.py`. The synthetic fixture is served only when no release folder is present. A release folder whose manifest cannot be converted stops startup. It does not fall back to the fixture.
- The database file is about 99 MB for statewide-001 and is not committed (see `.gitignore`). Rebuild it from the release with the import command in section 8.

## 7. OSRM routing

- `OSRM_URL` must point to a running OSRM server. Inside Docker use `http://osrm:5000`. Outside Docker use `http://localhost:5000`.
- Routing needs a prepared OSRM graph, `data/raw/osm/tamil-nadu.osrm`, built from an OpenStreetMap extract. The compose file runs `osrm-routed` from `data/raw/osm`.
- `docs/OSRM_SETUP.md` does not exist in this repository. The step-by-step OSRM preparation is not written. The compose file comment points to the README. Until the runbook is written, treat OSRM preparation as a manual, undocumented step.
- If routing is down, the app shows the cached route with its timestamp, or "ETA unavailable". It never shows a straight-line distance as an ETA.

## 8. Release import

The active database is built from a verified release with the import CLI. The command is `scripts/v2/import_release.py` (flags confirmed from its source):

```bash
.venv/Scripts/python.exe -I scripts/v2/import_release.py \
  --release-dir data/statewide/releases/statewide-001 \
  --db-path data/out/golden-v2.db
```

- `--release-dir` (required): folder containing `manifest.json`.
- `--db-path` (required): the active SQLite file to create or update.
- Output: one JSON line on stdout. Exit `0` means activated or unchanged. Exit `1` means rejected or failed, and the active database is untouched.
- Importing a release does not approve its clinical content.

## 9. Docker (prototype)

`Dockerfile` builds a Python 3.11 image with the v2 code only: `api/`, `core_v2/`, `contracts/v2/`, `db/v2/`, `config/v2/`, `scripts/v2/`, and the statewide-001 `manifest.json` and `dataset.schema.json`. The 99 MB database and the CSV and JSON release files are not copied into the image. The container runs as a non-root user. `docker-compose.yml` runs the API and an OSRM container.

```bash
docker build -t golden-hour-api .
docker compose up -d osrm api
docker compose run --rm api python -I scripts/v2/import_release.py \
  --release-dir /app/data/statewide/releases/statewide-001 --db-path /app/data/out/golden-v2.db
```

Compose does not publish any host port (section 5). Check the API from inside the network, for example `docker compose exec api python -c "import urllib.request as u; print(u.urlopen('http://localhost:8000/v2/health').read())"`.

## 10. Startup wiring

`install()` in `api/v2/__init__.py` calls `install_security(app, settings)` before any router is included. That runs `validate_startup`, which refuses unsafe real-mode configuration before anything is wired. A refused start stops the import of `api.main`, so `uvicorn` exits with the `StartupConfigError` message naming the variables (never their values).

Real mode (`SERVICE_MODE=real`) wires only the SQLite hospital repository from `DATABASE_URL`. Routing, voice, assessment, referral, navigation and guidance report `not_configured` and return 503 until their real implementations are wired.

## 11. Enrichment overlay (optional, local only)

The hospital enrichment overlay adds per-field evidence labels to `POST /v2/hospitals/nearby` and
`GET /v2/hospitals/{id}`. It is a local SQLite file built by `scripts/v2/load_enrichment_overlay.py`. It
is git-ignored and its redistribution status is unresolved, so do not copy it into a tracked file or image.

- Set `HOSPITAL_OVERLAY_PATH` in `.env` to the built file. Leave it empty to disable the overlay. A
  relative path resolves from the repository root.
- Build it with the release it will be used with:
  `.venv/Scripts/python.exe -I scripts/v2/load_enrichment_overlay.py --release-db <release .db>`.
  An overlay built without `--release-db` is reported as `unavailable`.
- `/v2/health` reports `services.overlay` in real mode: `not_configured` (unset or missing file),
  `configured` (readable and linked to the active release), or `unavailable` (unreadable, or linked to a
  different release). `configured` is not a connectivity or readiness check.
- Responses carry `overlay: null` when the overlay is not configured. Every overlay field has
  `evidence_status` (`documented_in_source`, `unknown`, or `conflicting`), its `source_ids` and `source_date`,
  and `redistribution: unresolved`. Unknown is shown as unknown, never as absent.
