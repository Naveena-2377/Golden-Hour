# Golden Hour 2.0 — Provider layer (M1-05, prototype)

Status: implemented as adapters behind protocols. Real adapters are disabled by default and are not tested
against the live voice API. Owner: M1.

## 1. Verified facts (live check, 2026-12-19)

Run with `./.venv/Scripts/python.exe scripts/v2/verify_providers.py`. The script reads keys from `.env` inside
Python, makes one tiny request per provider, and prints a JSON report without keys or response bodies.

| Provider | Model ID (from `.env`) | Endpoint (official docs) | Status | HTTP | Output |
|---|---|---|---|---|---|
| Anthropic Messages | `claude-haiku-5-5` | `POST https://api.anthropic.com/v1/messages`, header `x-api-key`, `anthropic-version: 2023-06-01` | ok | 200 | n/a |
| Sarvam TTS (Bulbul) | `bulbul:v4-flash` | `POST https://api.sarvam.ai/text-to-speech`, header `api-subscription-key`; body fields `text`, `language_code`, `model`, `output_audio_codec`, `speech_sample_rate` | ok | 200 | Raw PCM, no header, 58,880 bytes for a short sentence. 16 kHz was requested. The docs do not state the output sample rate in the response. |
| Sarvam STT (Saaras) | `saaras:v4` | `POST https://api.sarvam.ai/speech-to-text`, multipart `file` and `model` | skipped | n/a | No audio sample was given, so no live STT call was made. Round trip on synthetic audio: see section 5 (2026-12-19, 3 of 3 ok). |

Doc sources (fetched 2026-12-19): `platform.claude.com/docs/en/api/messages`,
`docs.sarvam.ai/api-reference-docs/text-to-speech/convert`, `docs.sarvam.ai/api-reference-docs/speech-to-text/transcribe`.

Notes:
- Sarvam's docs list `saaras:v4` as the default STT model and `saaras:v3` as legacy. They list `bulbul:v3` and
  `bulbul:v4-flash` as TTS models, and recommend `bulbul:v4-flash` for new integrations.
- The Sarvam REST STT endpoint is not streaming. No streaming STT WebSocket URL was found in the docs. The
  adapter therefore buffers up to 30 s of PCM and emits one final transcript, with no partials.
- The Anthropic minimal request on the docs page uses `x-api-key` and `anthropic-version: 2023-06-01`. The
  live check succeeded with those values.

## 2. What is implemented

Package `core_v2/providers/`:

- `base.py`: protocols `LLMExtractor`, `SpeechToText`, `TextToSpeech`; `ExtractionRequest` and
  `ExtractionResult` (state is always `proposed`); PCM constants (16 kHz, mono, 16-bit; 32,000-byte frames;
  3,200-byte TTS chunks); `require_real_provider`; `check_revision`; `StaleRevision`.
- `llm.py`: fixed extraction schema (single tool `record_observations`, 100 items max, `code` and `value` only),
  strict validator, `AnthropicLLMExtractor` (httpx).
- `stt.py`: `SarvamSTT`, buffered Saaras v4 adapter; frame checks (size, even byte count).
- `tts.py`: `SarvamTTS`, Bulbul adapter requesting `linear16` at 24,000 Hz; strips a WAV header if present, in both the REST response and the HTTP stream.
- `mock.py`: `MockLLMExtractor` (keywords, output still goes through the real validator), `MockSTT` (scripted
  events, per-event delay, idle timeout, closed count for cancellation), `MockTTS` (silence chunks).

Behaviour:
- Real adapters raise `ProviderUnavailable` unless `ENABLE_REAL_LLM=true` or `ENABLE_REAL_VOICE=true`.
- Keys are read from `os.environ` at call time only. No adapter stores a key, and every `repr` is key-free.
- The transcript is sent inside `<transcript_data untrusted="true">`. A literal closing tag in the transcript is
  escaped. The system prompt says the block is untrusted and that the model may only call the tool.
- Validation rejects: extra top-level keys (for example `destination`), extra item keys (for example
  `hospital_id`), codes outside `^[a-z][a-z0-9_]{0,63}$`, non-scalar values, non-list `observations`, more than
  100 items, free text around the JSON, and a `stop_reason` other than `tool_use` or `end_turn`.
- Invalid model output raises `InvalidModelOutput`, a `ProviderUnavailable` subclass with `retryable=true`.
- Stale or ahead revisions are rejected by `check_revision`. Older revisions raise `StaleRevision`. Newer
  revisions require a `context.update` first.

Tests: `tests/core_v2/test_providers.py`, 37 tests, no network (`httpx.MockTransport` and mocks only). Run:
`PYTHONPATH=. ./.venv/Scripts/python.exe -m pytest tests/core_v2/test_providers.py -q -p no:cacheprovider`.

## 3. What is not implemented or not verified

- **No live voice streaming has been tested.** The live check covered one TTS call and no STT call on real
  speech. The synthetic round trip (section 5) covered 3 TTS and 3 STT calls, but on TTS-made audio only. The
  real STT adapter is not streaming, and the TTS output sample rate is not independently confirmed.
- **No stateful Haiku conversation.** Each extraction is a single stateless call with the revision and
  patient in the data block. Bounded conversation history is not built.
- **No approved observation vocabulary.** `contracts/v2` has no enum of codes, so only the pattern is checked.
  Unknown but well-formed codes pass validation. The voice layer must add a vocabulary check when one exists.
- **Confirmation, corrections, unknowns, language changes, noise and partial-transcript errors** are not handled
  in the provider layer. They belong to the voice service (M2 gateway) and to the observation state machine.
- The keyword mock recognises only `breathing_difficulty` and `chest_pain`. It is not clinical logic.
- `MockSTT` consumes all audio before emitting events. It does not model streaming partials during audio.

## 4. Failure behaviour

- Provider disabled, not configured, HTTP error, network error, timeout, or invalid output:
  - LLM and TTS raise `ProviderUnavailable` or `RequestTimeout`. The voice gateway maps these to
    `PROVIDER_UNAVAILABLE` and the client switches to manual text input.
  - STT times out on a stalled audio stream or a slow provider with `RequestTimeout`.
- The manual text path (`text.input`) is independent of these adapters and must keep working.
- Logs must not contain transcripts, observations or keys. Adapters log nothing; errors carry only a reason
  code and an HTTP status.

## 5. Synthetic voice round trip (2026-12-19)

Run with `./.venv/Scripts/python.exe scripts/v2/voice_roundtrip.py`. The script makes Sarvam TTS audio for three
fixed sentences, saves it as 16 kHz mono WAV under `data/voice_samples/` (git-ignored), sends each file back to
Sarvam STT with the same language, and prints a JSON report. It reads the key from `.env` in Python. Keys are not
printed. The key was present.

**Result: STT verified on synthetic audio (3 of 3 ok).** TTS returned HTTP 200 for all three sentences.

| Sample | TTS language code | TTS HTTP | Audio | STT HTTP | STT format | Similarity (rough) | Transcript returned |
|---|---|---|---|---|---|---|---|
| Tamil | `ta-IN` | 200 | 102,400 bytes, 3.2 s | 200 | adapter | 1.000 | `ஒரு பைக் விபத்து, நபர் மயக்கத்தில் இருக்கிறார்.` |
| Tanglish | `en-IN` | 200 | 115,200 bytes, 3.6 s | 200 | adapter | 0.977 | `Oru bike accident, alu mayakkathula irukkar.` |
| English | `en-IN` | 200 | 122,880 bytes, 3.8 s | 200 | adapter | 1.000 | `A bike accident. The person is unconscious.` |

- **STT request format that worked:** the same shape as `core_v2/providers/stt.py`. That is a multipart POST to
  `https://api.sarvam.ai/speech-to-text` with header `api-subscription-key`, form fields `model=saaras:v4` and
  `input_audio_codec=pcm_s16le`, and the raw 16 kHz mono 16-bit PCM as the `file` part. The script's fallback
  (WAV file upload with `language_code`) was not needed.
- **Adapter change:** none. `core_v2/providers/stt.py` already sends the format that worked. Its `stream()` takes
  a `language` argument but does not send it to Sarvam, so the language is not passed to STT. The live run did
  not need it, but a language-specific call would need it added.
- **Similarity** is a normalised `difflib` ratio over NFC-lowercased text with punctuation removed. It is a rough
  check, not word error rate and not a clinical accuracy measure. The Tanglish score is lower because the
  transcript spelled "aalu" as "alu" and "irukkaar" as "irukkar".

Limits of this test:
- **Synthetic audio only.** The input was made by Sarvam's own TTS. It is clean, even-paced and in one voice. It
  says nothing about real callers, phone audio, noise, accents, crying, or background sound at a scene.
- **Round trip, not a ground-truth test.** STT was checked against the text we sent to TTS. That shows the two
  calls work together. It does not show STT accuracy on human speech.
- **Three short sentences.** The similarity score is from one sample per language and is not a benchmark.
- **Not clinical.** Nothing here measures whether an emergency term or observation is captured correctly.
- The TTS output sample rate is requested as 24 kHz and was confirmed by a live stream check (client playback
  check pending). The response has no header that states the rate.
