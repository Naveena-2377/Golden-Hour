# Golden Hour 2.0 — Security controls and threats (prototype)

Status: prototype. This is a threat list and a record of controls, not a production security assessment. Nothing here makes the system safe for real patients or real emergency use. There is no user authentication, no authorisation model, no penetration test and no clinical or information-security approval.

Each row names the control and the test that proves it. "No automated test" means the control is a design rule or an open item, and is listed so a reviewer can check it by hand.

## 1. Threats and controls

| # | Threat | Control | Proven by |
|---|---|---|---|
| T1 | Provider keys leak to the browser or into the repository | Keys are read only on the server (`ANTHROPIC_API_KEY`, `SARVAM_API_KEY`). `.env` is git-ignored; only `.env.example` (empty values) is tracked. `/v2/health` reports dependency states only. | `test_health_contains_no_secret_values` (fake secret set in env, absent from response body). Repository check of `.env.example`: no values. No automated scan of `web/` for `VITE_` keys: open item. |
| T2 | Keys in logs or error text | `RedactingFilter` rewrites messages, arguments and tracebacks. It removes key-like assignments, `sk-` tokens, bearer tokens. Startup errors name variables, never values. | `test_redaction_removes_sensitive_values`, `test_logging_filter_redacts_message_args_and_traceback`, `test_placeholder_provider_key_is_refused_and_value_not_shown` |
| T3 | GPS and patient data in logs | `RedactingFilter` removes decimal coordinates with 4 or more places, emails and phone-like digit runs. Voice gateway logging policy: session ID, event type, sequence, error code and sizes only (`docs/v2/05_VOICE_PROTOCOL.md` section 7). | `test_redaction_removes_sensitive_values` (coordinates, phone, email cases), `test_redaction_keeps_ordinary_text`. The voice logging policy has no automated log-content test: open item. |
| T4 | Phone number or email entered in a free-text field and logged | Redaction on log output as above. Contact data rules in `04_DATA_CONTRACT.md` section 2 keep raw registry mobiles and emails out of public exports. | Redaction tests above. The public-export rule (no raw registry mobile or email in exports) has no M2-05 test: open item. |
| T5 | Emergency number handling (a real call from the prototype, or a false claim of dispatch) | The backend never dials. Call 108 is a simulation in the app and never gated. The engine sets `destination_authorized` to false and never authorises transport. | `test_destination_authorized_true_is_rejected` (`tests/api_v2/test_foundation.py`). The Call 108 simulation popup is a UI rule in `06_WORKFLOWS.md`; no backend test in M2-05. |
| T6 | Client tries to set its own care requirements | Server recomputes the care profile. Requests with care requirement fields are rejected. | `test_client_supplied_care_requirements_are_rejected` (`tests/api_v2/test_rest_endpoints.py`) |
| T7 | Injection through request fields | Request models reject unknown fields (extra fields forbidden). Input length and list bounds in `models.py` (`MAX_TEXT` 2000, observation and patient caps). SQL uses `?` parameters everywhere in `repository.py` and `importer.py`. | `test_extra_fields_are_rejected`, `test_extra_field_in_referral_request_is_rejected_over_http`, `test_spatial_search_rejects_invalid_input`. The parameterised-SQL property is a code review finding, not a fuzz test. |
| T8 | Path traversal and symlink reads of release assets | Asset route accepts only manifest-listed names, resolves paths, refuses `..`, encoded separators, absolute paths and symlinks, and checks SHA-256 before serving. | `test_asset_traversal_and_absolute_paths_are_rejected`, `test_asset_symlink_is_not_served`, `test_asset_with_wrong_bytes_is_not_served`, `test_asset_not_in_manifest_is_404` |
| T9 | Malicious or oversize release import | Importer verifies manifest hashes and schema, validates before activation, and activates in one transaction. A rejected release leaves the active database unchanged. | `test_hash_mismatch_is_rejected`, `test_invalid_release_is_rejected_and_previous_release_still_served`, `test_cli_exits_nonzero_on_rejection` (`tests/api_v2/test_importer.py`) |
| T10 | CORS wildcard exposes the API to any origin in real mode | `validate_startup` refuses `*` in `CORS_ORIGINS` in real mode. The v2 CORS policy is limited to `/v2` and its methods and headers are fixed. | `test_wildcard_cors_is_refused_in_real_mode`, `test_real_mode_refuses_wildcard_cors_at_install` |
| T11 | Request flooding from one client (REST) | Token bucket per client IP on `/v2` HTTP. Over the limit: 429 with the standard envelope (`RATE_LIMITED`) and `Retry-After`. Limits are configurable. Memory is bounded (10,000 tracked IPs). | `test_rest_burst_gets_429_with_standard_envelope`, `test_token_bucket_refills_over_time`, `test_keyed_limiter_isolates_keys_and_forgets_sessions`, `test_rest_rate_limit_does_not_touch_v1_paths` |
| T12 | Message flooding on the voice WebSocket | Token bucket per session (`KeyedRateLimiter` keyed by `session_id`). Frame size limit 32,000 bytes, text limit 2,000 characters, session length 300 s, idle 60 s, bounded outbound queue (in `voice_gateway.py`). | Rate limiter unit tests above. Gateway limits: `test_oversized_binary_frame_is_rejected_and_session_stays_open`, `test_text_over_2000_characters_is_rejected_and_session_continues`. The per-session WebSocket rate limit is not yet called by the gateway: see section 3. |
| T13 | Oversized request bodies (memory exhaustion) | Body limit 256 KB by default (`MAX_REQUEST_BODY_BYTES`) on `/v2`. Declared and chunked bodies are both refused with 413 and the envelope (`INVALID_REQUEST` with status 413). | `test_oversize_body_with_content_length_gets_413_envelope`, `test_oversize_chunked_body_gets_413_envelope`, `test_default_256_kb_limit_is_enforced`, `test_body_within_limit_reaches_the_route` |
| T14 | Demo data or demo rules reach a real deployment | Real mode refuses `DEMO_MODE=true` together with a real adapter, unless `ALLOW_UNSAFE_DEMO_WITH_REAL=true` is set explicitly. The override is logged as a warning. Default is refuse. | `test_demo_with_real_adapter_is_refused_by_default`, `test_demo_with_real_adapter_allowed_only_with_explicit_override` |
| T15 | Misconfigured real mode starts with missing or placeholder values | `validate_startup` collects every problem and refuses start. Missing `DATABASE_URL`, `OSRM_URL` (or non-http URL), placeholder or short provider keys, all refused. | `test_real_mode_missing_database_url_is_refused`, `test_real_mode_missing_osrm_url_is_refused`, `test_missing_provider_key_is_refused_only_when_adapter_enabled`, `test_invalid_flag_names_the_variable`, `test_valid_real_mode_starts` |
| T16 | Internal details in error responses | `/v2` error responses use a fixed envelope. Tracebacks go to the server log only. Core messages are shown only in demo mode, never for internal errors. | Design in `api/v2/errors.py`. No dedicated test in M2-05: open item. |
| T17 | Client IP spoofing via forwarded headers | The rate limit uses the socket peer address only. `X-Forwarded-For` is ignored. Behind a proxy, uvicorn must be told which proxy to trust (`07_DEPLOYMENT.md` section 5). | Design. Not tested: open item. |
| T18 | Vulnerable or drifting dependencies | `pyproject.toml` uses minimum versions (`>=`). The lock state of the Python side is not pinned in this repository. | Not tested. Open item: add a pinned lock file and run an audit before any trial. |

## 2. Rate-limit and size settings (defaults)

| Setting | Default | Scope |
|---|---|---|
| `MAX_REQUEST_BODY_BYTES` | 262144 (256 KB) | `/v2` HTTP bodies |
| `RATE_LIMIT_REST_BURST` | 60 | per client IP, `/v2` HTTP |
| `RATE_LIMIT_REST_PER_MINUTE` | 120 | per client IP, refill rate |
| `RATE_LIMIT_WS_BURST` | 50 | per voice session |
| `RATE_LIMIT_WS_PER_SECOND` | 20 | per voice session, refill rate |

Settings are read and checked at startup. Invalid values refuse startup and name the variable.

## 3. Open items and wiring

- `api/v2/__init__.py` `install()` must call `install_security(app, settings)`. Until it does, startup validation, redaction, REST rate limit and body limit are tested but not enforced.
- `api/v2/voice_gateway.py` must call the WebSocket limiter (`app.state.v2_ws_limiter`) for each incoming message, and `forget(session_id)` on close. Until it does, the per-session limit is not enforced.
- Error code for 413 and 429: the contract enum has no 413 code. A body-size refusal uses `INVALID_REQUEST` with HTTP status 413. Rate-limit refusals use `RATE_LIMITED` with HTTP 429.

## 4. Intentionally absent

These are not in this prototype and must not be presented as present:

- User authentication, sessions, roles and authorisation. Anyone who can reach the API has full read access to the /v2 surface.
- Audit identity: the "who gave the instruction" record in the workflow is not tied to a verified user.
- Encryption at rest for the SQLite file, and backups.
- A WAF, bot protection, or distributed rate limiting. The limiter is in memory and per process.
- TLS termination in the app (section 1 of `07_DEPLOYMENT.md`).
- Patient data retention and deletion policy.
- A penetration test, dependency audit, or clinical safety case.
