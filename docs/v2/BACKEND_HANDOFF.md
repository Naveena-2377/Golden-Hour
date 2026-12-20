# Golden Hour 2.0 backend handoff (prototype, M2)

Status: prototype. Read `08_SECURITY.md` and `07_DEPLOYMENT.md` first. Nothing here is deployed to production hosting, has
user authentication, or has clinical approval. Assessment, referral, navigation and guidance rules are MOCK RULES and are
not the real rules.

## 1. Startup

From the repository root (Git Bash on Windows uses `.venv/Scripts/...`):

```bash
# Mock mode. No keys, no database, no routing server needed.
.venv/Scripts/python.exe -m uvicorn api.main:app --reload --port 8000

# Real repository mode (after the import in section 4). Values come from .env or the environment.
SERVICE_MODE=real DATABASE_URL=sqlite:///data/out/golden-v2.db OSRM_URL=http://localhost:5000 \
DEMO_MODE=false .venv/Scripts/python.exe -m uvicorn api.main:app --port 8000
```

Real mode refuses to start unless `DATABASE_URL` and `OSRM_URL` are set, `CORS_ORIGINS` has no `*`, and `DEMO_MODE=true` is not
combined with a real adapter. The error names the variables, never their values. Docker and reverse proxy: `07_DEPLOYMENT.md`
sections 5 and 9.

## 2. Environment variables (names only)

Set these in `.env` (never commit it). The template is `.env.example`.

| Name | Purpose |
|---|---|
| `SERVICE_MODE` | `mock` (default) or `real` |
| `DEMO_MODE` | `true` by default. Labels outputs as demo |
| `DATASET_VERSION` | Active release version (default `statewide-001`) |
| `DATASET_DIR` | Folder holding `<version>/manifest.json`. Default `data/statewide/releases` |
| `DATABASE_URL` | SQLite URL of the imported release. Required in real mode |
| `OSRM_URL` | Routing server. Required in real mode. Not wired to a client yet (section 7) |
| `CORS_ORIGINS` | Comma-separated origins for `/v2` only. No `*` in real mode |
| `ENABLE_REAL_LLM`, `ENABLE_REAL_VOICE` | Off by default. Turn on a real provider adapter |
| `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL` | LLM adapter (server side only) |
| `SARVAM_API_KEY`, `SARVAM_STT_MODEL`, `SARVAM_TTS_MODEL` | Voice adapters (server side only) |
| `ALLOW_UNSAFE_DEMO_WITH_REAL` | Logged override for demo mode with a real adapter. Do not use outside a test |
| `VOICE_MAX_SESSION_SECONDS` | Session maximum (default 300) |
| `VOICE_IDLE_TIMEOUT_SECONDS`, `VOICE_PROVIDER_TIMEOUT_SECONDS` | Read by the voice gateway. Defaults 60 and 10 |
| `MAX_REQUEST_BODY_BYTES` | JSON body limit (default 262144) |
| `RATE_LIMIT_REST_BURST`, `RATE_LIMIT_REST_PER_MINUTE` | Per client IP REST limit (defaults 60, 120) |
| `RATE_LIMIT_WS_BURST`, `RATE_LIMIT_WS_PER_SECOND` | Per voice session message limit (defaults 50, 20) |

`GET /v2/health` reports dependency states only. It never returns key values, and tests check this.

## 3. Endpoints

| Method and path | Mock mode | Real mode (`SERVICE_MODE=real`) |
|---|---|---|
| `GET /v2/health` | Implemented. All states `mock` | Implemented. `database` is `configured`, others `not_configured`. Never `ready` (no probe) |
| `GET /v2/dataset/manifest` | Implemented. Serves the release manifest when `DATASET_DIR/<version>/manifest.json` exists (converted by `api/v2/release_manifest.py`). Otherwise the synthetic fixture | Implemented from the active database row |
| `GET /v2/assets/{version}/{filename}` | Implemented for files listed in the release manifest, with hash checks. Blocked by the open `_Replay` bug (section 7) | 404. No release folder is served in real mode |
| `POST /v2/hospitals/nearby` | core_v2 mock repository | Implemented from the imported database (SQLite repository) |
| `GET /v2/hospitals/{hospital_id}` | core_v2 mock repository | Implemented from the imported database |
| `POST /v2/assessment` | core_v2 mock rule. MOCK RULE, NOT CLINICAL | 503 `PROVIDER_UNAVAILABLE` (not wired) |
| `POST /v2/referrals/evaluate` | Real mode: `api/v2/referral_engine.py`. Explicit `care_requirements` (user_selected, vocabulary only, never inferred from observations). Capability comparison (documented / absent / unknown / conflicting, with evidence IDs), progressive radius from `config/v2/referral.yaml`, OSRM road ETA (`eta_status: unavailable` when routing is down, never a straight-line ETA). `CLINICAL_RULES_APPROVED` defaults to false: ranked candidates and exclusions only, `clinical_rules: not_approved`, no primary. Approval true with no approved rules file fails closed with 503. Mock mode: core_v2 mock, placeholder rules. | Real mode: 503 not_configured when the release DB or OSRM is not configured. Approval true without an approved rules file: 503 PROVIDER_UNAVAILABLE. Contract change request to the lead: additive optional fields and a nullable `route` in `contracts/v2/domain.schema.json` and the `api.types.ts` mirror. |
| `POST /v2/navigation/route` | core_v2 mock routing. No real OSRM client | 503 (not wired) |
| `POST /v2/guidance` | core_v2 mock guidance | 503 (not wired) |
| `WS /v2/ws/voice` | Mock voice service (synthetic transcript and audio, labelled MOCK) | Not wired. The handler raises, so the socket fails |

Every error uses the envelope in `contracts/v2/`: `{"error": {"code", "message", "retryable", "request_id", "details"}}`. The
voice WebSocket sends the same error shape as events. Rate limits return `RATE_LIMITED`, retryable, with `Retry-After` on REST.

## 4. Import a release and serve it

```bash
.venv/Scripts/python.exe -I scripts/v2/import_release.py \
  --release-dir data/statewide/releases/statewide-001 --db-path data/out/golden-v2.db
```

One JSON line on stdout. Exit 0 means activated or unchanged. Exit 1 means rejected or failed, and the active database is
untouched. The database is about 99 MB and is not committed. Importing a release does not approve its clinical content.

## 5. Tests and lint

```bash
PYTHONPATH=. ./.venv/Scripts/python.exe -m pytest tests/python tests/contracts_v2 tests/core_v2 tests/api_v2 tests/config_v2 tests/data_v2 -q -p no:cacheprovider
./.venv/Scripts/python.exe scripts/v2/validate_vocab.py
./.venv/Scripts/ruff.exe check api/v2 core_v2 scripts/v2/import_release.py tests/api_v2 tests/core_v2 tests/contracts_v2 tests/config_v2 tests/data_v2
```

Last observed counts are in section 8. CI (`.github/workflows/ci.yml`, job `python`) runs the same set.

## 6. Mock switching

Mock is the default. `SERVICE_MODE=mock` uses the core_v2 mocks for every service. Switch to real mode with `SERVICE_MODE=real`
and `DATABASE_URL`. Only the hospital endpoints use the database. The other services are not wired in real mode and return 503
until their real implementations exist. `DATASET_DIR` changes which release manifest mock mode advertises. It does not change the mock
hospital data.

## 7. Known limitations and blockers

- No authentication or authorisation on any endpoint. Anyone who can reach the API can call it.
- TLS is not terminated by the app. Use a reverse proxy (`07_DEPLOYMENT.md` section 5). Compose publishes no host port.
- No production hosting, monitoring or managed database. No clinical approval. Real emergency dispatch is not connected.
- Rate limits and voice session state are in memory. A restart resets them. The limiter forgets the least recently used key when it reaches 10,000 keys.
- **Open bug, `api/v2/security.py` (owner: security):** `RequestBodyLimitMiddleware._Replay` returns `http.disconnect` right after
  replaying the body. Starlette's `FileResponse` listens for disconnect, so the streamed body is cut off (status 200, empty body). This
  breaks `GET /v2/assets/...` and fails 3 tests (`test_rest_endpoints.py` x2 and `test_integration.py::test_every_rest_endpoint_once`).
  The fix is to block on a never-set event after the replayed body, instead of returning disconnect. This was verified with a
  scratch monkeypatch only. `security.py` was not edited here.
- Real voice is not wired. `get_voice_service_for_ws` refuses anything except mock, and no real `VoiceService` adapter exists.
- Real providers: the Haiku model (LLM extraction) was verified live. Sarvam TTS was verified live. Sarvam STT was not verified (`09_PROVIDERS.md`).
- Routing: no OSRM client is wired. Navigation and ETA are mock. The routing server needs a manually prepared graph (`07_DEPLOYMENT.md` section 7).
- Data: redistribution terms are UNKNOWN for all data sources. The statewide-001 release carries a referral-eligible directory flag. That flag is not clinical approval, and no live bed, stock or staff availability is asserted.
- The release manifest has no `source_cutoff` (null). The adapter passes null through, which the contract allows.
- Mock mode mixes sources: with a release manifest present, `/v2/dataset/manifest` describes statewide-001 while hospital endpoints still serve the synthetic fixture. Real mode avoids this.
- Node 20 is not verified for the helper PWA build in this environment. CI job `node` is the first run.
- The voice session has no per-user identity. Rate limits are per session and per client IP only.
- Docker: see section 9 for what was built.

## 8. Test counts (last observed)

Environment: Windows, Python 3.11 in `.venv`. Counts are from the final runs for this change set (pytest `-q`).

| Folder | Result |
|---|---|
| `tests/python` (v1 regression) | 449 passed |
| `tests/contracts_v2`, `tests/core_v2`, `tests/config_v2` | 556 passed in one combined run with `tests/python` (see note) |
| `tests/api_v2` | 191 passed, 3 failed, 1 skipped. All three failures are the `security.py` replay bug in section 7 (`test_rest_endpoints.py` x2, `test_integration.py::test_every_rest_endpoint_once_with_contract_bodies`) |
| `tests/data_v2` | 86 passed locally (about 170 s, including the release build from the tracked raw inputs). CI runs the full folder in its own `data` job. The python job deselects the 8 release-build tests (78 pass there) to stay under 10 minutes |
| `tests/api_v2/test_voice_gateway.py`, repeated 5 times | 19 passed each time |

Note: the 556 figure is one combined run of `tests/python`, `tests/contracts_v2`, `tests/core_v2` and `tests/config_v2`. `tests/python` alone is 449 passed.

## 9. Docker

`Dockerfile` copies only the v2 code and the statewide-001 manifest and schema. Compose mounts the release folder read-only and keeps the
database in the `golden-db` volume. Import the release into the volume with the command in `07_DEPLOYMENT.md` section 9.

## 10. What M2 needs from M1

- A live `VoiceService` adapter (STT, LLM extraction, TTS) that `get_voice_service_for_ws` can return in real mode, with an interface
  that matches `core_v2.interfaces.VoiceService`.
- Sarvam STT live verification, with the result recorded in `09_PROVIDERS.md`.
- Routing client interface for OSRM, so navigation and ETA can leave mock mode.
- The approved assessment, referral and guidance rules and their owner. Until then M2 keeps the MOCK RULE services and marks them.
- Redistribution terms for every data source, and a decision on the statewide-001 referral-eligible flag before any release leaves the team.
