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
- Note: the repository's `docker-compose.yml` currently publishes `8000:8000` with no proxy. Fix that before any networked trial.

## 6. Database volume and read-only assets

- The active database is the SQLite file in `DATABASE_URL`, by default `data/out/golden-v2.db`. Its folder must be writable by the API user. Keep backups outside the repository.
- The published release folder `data/statewide/releases/<dataset_version>/` is read-only input. The API serves only files listed in its manifest, with hash checks. The API process should not have write access to it. In compose, mount it read-only (for example `./data/statewide:/app/data/statewide:ro`) when the stack is changed. The current compose file mounts all of `./data` read-write, which is a known gap.
- The database file is about 99 MB for demo-001 and is not committed (see `.gitignore`). Rebuild it from the release with the import command in section 8.

## 7. OSRM routing

- `OSRM_URL` must point to a running OSRM server. Inside Docker use `http://osrm:5000`. Outside Docker use `http://localhost:5000`.
- Routing needs a prepared OSRM graph, `data/raw/osm/tamil-nadu.osrm`, built from an OpenStreetMap extract. The compose file runs `osrm-routed` from `data/raw/osm`.
- `docs/OSRM_SETUP.md` does not exist in this repository. The step-by-step OSRM preparation is not written. The compose file comment points to the README. Until the runbook is written, treat OSRM preparation as a manual, undocumented step.
- If routing is down, the app shows the cached route with its timestamp, or "ETA unavailable". It never shows a straight-line distance as an ETA.

## 8. Release import

The active database is built from a verified release with the import CLI. The command is `scripts/v2/import_release.py` (flags confirmed from its source):

```bash
.venv/Scripts/python.exe -I scripts/v2/import_release.py \
  --release-dir data/statewide/releases/demo-001 \
  --db-path data/out/golden-v2.db
```

- `--release-dir` (required): folder containing `manifest.json`.
- `--db-path` (required): the active SQLite file to create or update.
- Output: one JSON line on stdout. Exit `0` means activated or unchanged. Exit `1` means rejected or failed, and the active database is untouched.
- Importing a release does not approve its clinical content.

## 9. Docker (prototype)

`Dockerfile` builds a Python 3.11 image and `docker-compose.yml` runs the API and an OSRM container. Known gaps before this can run:

- The Dockerfile copies only `pyproject.toml`, `pipeline/` and `api/`. The v2 code also imports `core_v2/` and reads `contracts/v2/` and `scripts/v2/`. The image will not import v2 as written. Fix the Dockerfile before using compose.
- Compose publishes port 8000 over plain HTTP (section 5).
- The `./data` mount is read-write (section 6).

## 10. Startup wiring

`validate_startup` runs when `install_security(app, settings)` is called, which must happen in `api/v2/__init__.py` `install()`. A refused start stops the import of `api.main`, so `uvicorn` exits with the `StartupConfigError` message. Until that call is wired, the checks in `security.py` are tested but not enforced at startup.
