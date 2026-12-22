# Golden Hour 2.0 — Voice protocol (prose contract)

Status: APPROVED by the lead engineer on 2026-12-19 for M1 and M2 implementation. M2 review pending.
Machine-readable contract: `contracts/v2/voice.schema.json`. Types: `contracts/v2/api.types.ts`.
Endpoint: WebSocket `/v2/ws/voice`. Provider adapters belong to M1 (`core_v2/ai`). The gateway belongs to M2.

Scope: this document covers transport rules, state rules, and limits. It does not cover prompts, provider choice, or clinical content. The model and provider IDs are in `.env.example` and are verified under plan M1-05.

## 1. Framing

- **Text frames** carry the JSON envelope in `voice.schema.json`. Every message has `protocol_version: "2.0"`, `type`, `session_id`, `turn_id`, `incident_revision`, `sequence`, `timestamp`, and `payload`.
- **Binary frames** carry PCM audio only. Input is signed 16-bit little-endian, mono, 16 kHz (`pcm_s16le`). Each binary frame is at most **32,000 bytes** (1 second of input). Larger frames are rejected with `INVALID_REQUEST`, recoverable.
- Output audio format is announced in `audio.output.start`. It is `pcm_s16le` at a sample rate the server states. The live service announces the Sarvam Bulbul rate, 24 kHz. Clients must read the announced rate and not assume a fixed value. Do not claim support for any other format.

## 2. Sequence rules

- `sequence` is a non-negative integer, starts at 0 per direction, and increases by exactly 1 for each message sent by that side. A gap or repeat is a protocol error: the receiver sends `error` (`INVALID_REQUEST`, not recoverable) and closes.
- Binary frames are not counted in `sequence`. They belong to the most recent `audio.start` (input) or `audio.output.start` (output).
- Events from a cancelled response are dropped by the client after `response.cancel`. The server stops sending that response's text and audio. See section 5.

## 3. Session state

```
(connect) -> AWAITING_START --session.start--> READY --session.ready--> ACTIVE
ACTIVE: one input turn may be open at a time (audio.start ... audio.commit, or text.input)
ACTIVE --session.end | timeout | error--> CLOSED (session.closed is sent)
```

- The client sends `session.start` first. The server answers with `session.ready` and lists supported formats. Any other first message is a protocol error.
- **One active input turn.** `audio.start` while a turn is open is an error. `audio.commit` closes the open turn. `turn_id` on `audio.start` and `audio.commit` must match.
- **One active output response.** The server does not start a second `assistant.text.*` or `audio.output.start` before the first response ends or is cancelled.
- `text.input` is a complete turn on its own. It uses the same observation pipeline as voice.
- `context.update` and `observation.confirm` may arrive in any state after `session.ready`. The server must not treat `context.update` as confirmation.

## 4. Observation rules

- `observation.proposed` carries model-extracted observations with status `reported`. They are **not** facts until the client sends `observation.confirm` for the same `patient_id`.
- The server never emits an observation as `confirmed` on its own.
- Corrections, unknowns and conflicting values use the observation `status` values defined in `domain.schema.json`. The server does not infer diagnosis or death.
- Assistant text is limited to reviewed content or structured tool results. It must not invent treatment or destinations.

## 5. Cancellation and termination

- `response.cancel` names a `response_id`. The server stops generating for that response and sends `audio.output.end` for it. No further `assistant.text.delta` or binary audio for that `response_id` is sent after the cancel is received. Events already in flight may arrive before `audio.output.end`. The client drops them.
- Cancellation of an input turn is done by `session.end` or a timeout. There is no separate input-cancel message in this version.
- After `session.closed`, the server sends no more messages and closes the socket. The client discards queued audio.
- **Reconnect:** a new socket starts a new session with `session.start`. Old audio and responses are never replayed. The client keeps the incident state and re-sends `context.update`.

## 6. Limits and timeouts

| Item | Value | Source |
|---|---|---|
| Max session length | 300 s | `VOICE_MAX_SESSION_SECONDS` in `.env.example` |
| Idle timeout (no message or audio) | 60 s | Lead-engineer decision 2026-12-19, for M2 review |
| Max binary frame | 32,000 bytes | Lead-engineer decision 2026-12-19 |
| Max text input | 2,000 characters | `contracts/v2/domain.schema.json` (`boundedText`) |
| Max observations per patient | 100 | `domain.schema.json` |
| Max patients per incident | 20 | `domain.schema.json` |
| Outbound queue per session | bounded; drop oldest audio, never observation events | Lead-engineer decision 2026-12-19, for M2 review |

When a bound is hit, the server sends `error` with `recoverable: true` where the client can retry, and `recoverable: false` where it cannot.

## 7. Errors and privacy

- Errors use the same envelope as REST (`code`, `message`, `retryable`, `request_id`) plus `recoverable`.
- Logs must not contain raw audio, transcripts, observations, GPS coordinates, or patient data. Log session ID, event type, sequence, and error code only.
- Provider failures map to `PROVIDER_UNAVAILABLE`. The client then switches to manual text input, which must always remain available.

## 8. Test requirements (M2-04 and M1-05)

- Mock streaming: partial and final transcripts, proposed and confirmed observations, text and audio output, in order.
- Cancellation: no audio or text for a cancelled `response_id` after `response.cancel`.
- Malformed frames: wrong sample rate, oversize frame, sequence gap, second `audio.start` while a turn is open.
- Disconnect and reconnect: no replay of old audio.
- Provider timeout: `error` with `PROVIDER_UNAVAILABLE`, then manual fallback still works.
