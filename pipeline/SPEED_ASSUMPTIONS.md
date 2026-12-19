# Day/Night Speed Assumptions (Task 11 / M2-09)

## Current status: placeholders, not calibration

The repository currently ships **placeholder** period multipliers in
`config/speeds.yaml`:

| Setting | Placeholder value | Meaning |
| --- | --- | --- |
| `day` | `1.0` | Multiplier applied to OSRM base travel seconds for daytime planning results. |
| `night` | `1.0` | Multiplier applied to OSRM base travel seconds for night-time planning results. |
| `night_from` / `night_to` | `"20:00"` / `"06:00"` | Local clock window used by selection/snapping to classify an evaluation timestamp as night. |
| `stabilise_scenarios_min` | `[30, 120]` | Fixed Red staged-scenario durations in minutes; never multiplied by period assumptions. |
| `handover_min` | `0` | Explicit handover placeholder in minutes; never multiplied by period assumptions. |

These values are labelled as assumptions, not measured travel speeds.  Final
calibration is **blocked** on M1's documented road-leg observations (live
vehicle timing data with day/night sample coverage).  No calibration has been
fabricated, and no claim is made that the current placeholders represent real
traffic conditions.

## Where the multipliers are applied

All routing outputs (`travel`, `hospital_travel`) remain **unadjusted OSRM
base seconds** in SQLite.  The period multiplier is applied once, at planning
time, to every travel leg:

- Candidate first legs: `round_half_away(base_seconds * multiplier)`.
- Required hospital-to-hospital second legs (Red staged plans):
  `round_half_away(h2h_seconds * multiplier)` exactly once.
- Fixed stabilise durations (`stabilise_min * 60`) and `handover_min * 60`
  receive no multiplier.
- Gap minutes are computed from the adjusted leg seconds and are planning
  outputs; stored raw matrices are never overwritten.

## Consistency across engines and outputs

- Python selection (`pipeline/select.py`), gap analysis (`pipeline/gap.py`),
  and pack authoring (`pipeline/pack.py`) read the period multiplier from the
  routing run / pack (`speed.day`, `speed.night`).
- The TypeScript engine (`packages/engine/src/select.ts`) applies the same
  multiplier to the first leg and any required second leg, matching the
  contract vectors and parity cases.
- GeoJSON gap output exposes the applied multipliers and fixed scenario values
  under `meta.assumptions`; pack JSON carries them under `speed`.
- Gap and pack reports emit a warning while both multipliers remain the
  placeholder `1.0`, stating that calibration is pending M1 road-leg
  observations.

## Recalibration procedure (when M1 observations are available)

1. Receive and review M1's documented road-leg observations with sufficient
   daytime and night-time coverage.
2. Compare observed durations against OSRM estimates and investigate outliers
   and unit consistency.
3. Agree and record a reproducible calibration method before choosing final
   multipliers; do not extrapolate beyond the observed coverage.
4. Update `config/speeds.yaml` and remove the placeholder labels/warnings.
5. Generate a new routing run (or re-derive with explicit run metadata), then
   new gap outputs and a new immutable pack version with the updated speeds.
6. Re-run parity and regression tests and record the calibration limitations in
   `pipeline/REPRODUCIBILITY.md`.

Regenerate affected routing runs, gap outputs and packs (as a new immutable
pack version) whenever speed assumptions change.
