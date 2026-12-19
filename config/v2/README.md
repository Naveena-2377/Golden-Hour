# Golden Hour 2.0 - vocabulary and rule metadata (config/v2)

**NOT CLINICAL.** These files define prototype vocabularies, a question bank and mock rule
metadata. Clinical thresholds are NOT defined in this build. No clinical review is assigned for
this build (project owner decision 2026-12-19).

## Status

- Draft vocabulary version `2.0-draft-001`.
- Approved by lead engineer 2026-12-19 for prototype use only.
- No clinical approval. Tamil and Tanglish text is a draft, unreviewed by a native speaker.
- Rules are demo-only mocks. They mirror `MockAssessmentService` in `core_v2/mocks/services.py`.

## Files

| File | What it holds |
|---|---|
| `observations.yaml` | Observation codes with English and Tamil labels, value type, unit, allowed enum values, allowed statuses and the `critical` flag. |
| `capabilities.yaml` | Capability catalog (emergency, equipment, infrastructure, blood_service) and normalized specialty codes. Every entry has `evidence_required: true`. The 40 TPA flags are not here. |
| `questions.yaml` | Multilingual question bank (English, Tamil, Tanglish). Each question id starts with `Q_` and references one observation. |
| `rules.yaml` | Rule and version metadata: `rules_version`, status `demo_only`, clinical review state, and the mock rule in plain words. |
| `aliases.yaml` | Maps the 40 exact TPA flag columns to normalized specialty codes (all `proposed`) and maps registry "Type of Establishment" values to the dataset `facility_type` enum. |

Validation: `scripts/v2/validate_vocab.py` (run with `.venv/Scripts/python.exe`). It exits non-zero on any error.
Tests: `tests/config_v2/test_vocab.py`.

## Known discrepancies (not resolved here)

- **Observation statuses.** `observations.yaml` uses reported, confirmed, corrected, unknown
  (workflow section 3). The frozen `contracts/v2/domain.schema.json` uses reported, confirmed,
  unknown, conflicting. The validator prints this as a warning. The lead engineer must decide.
- **Unrecognised registry types.** `aliases.yaml` maps an unrecognised type to `other` with the
  raw text kept. `data_v2/registry_link.py` maps it to `unknown`. Reconcile in the importer.
- **`follow_up_procedure`** is a scheme procedure flag, not a specialty. It maps to `null`.

## Change control: adding or changing an observation

Vocabulary changes are never made alone. Use one commit that contains all of:

1. **Schema.** The contract change request to the lead engineer. Contracts under
   `contracts/v2/` are frozen; this package does not edit them directly.
2. **Mirror.** The matching entry in `observations.yaml` (and `questions.yaml` if it is
   needed), plus any capability or alias change in `capabilities.yaml` or `aliases.yaml`.
3. **Fixtures.** Updated `contracts/v2/fixtures` that use the new code, if any.

Then run `scripts/v2/validate_vocab.py` and `tests/config_v2`. Both must pass.

Rules for every entry:

- Codes match `^[a-z][a-z0-9_]{0,63}$` and are unique.
- Tamil and Tanglish strings are marked as draft, with a comment.
- Do not add a clinical threshold. Enum values are category labels only.
- A `critical: true` observation needs at least one question.
- A TPA alias target must exist in `capabilities.yaml`.

## Not in this build

- No live availability, staffing, bed, blood stock or ambulance status.
- No clinical thresholds, triage scores or clinical guidance.
- No approved Tamil or Tanglish wording.
