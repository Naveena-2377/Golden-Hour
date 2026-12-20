# Engine plan: Red destination behaviour (implements section 16 of 13_PRODUCT_RULES_V2.md)

Status: implemented 2026-12-19 in TypeScript, Python and the reference vectors. Not clinically approved. Frontend frozen.

Verification at implementation: engine 274 passed; Python v1 suite 450 passed; shared vectors pass; helper tests 233 of 234 pass, the one failure is the frozen test listed under frontend changes.

## Decisions applied

1. **No distance cut-off.** `red_l1_max_km` is removed (done in the previous step).
2. **Primary Red recommendation is the nearest Level 1 hospital** by road estimate, with reason `L1_NEAREST`. The old reason `L1_WITHIN_RANGE` is retired because no range check exists.
3. **Stabilisation is an option, not a selection.** When a Level 2/3 hospital is reached sooner than the Level 1 hospital, the result carries `stabilise_option` with `status: "requires_protocol"`. The plan does not change. Selecting it needs an approved protocol or professional instruction.
4. **No Level 1 candidate at all.** The engine falls back to the nearest stabilise hospital with reason `NO_L1_FOUND`, the existing behaviour. This is a fallback for missing data and is listed for clinician review.
5. **Yellow and Green** keep their existing preference rules. `stabilise_option` is `null` for them.
6. **Rules version** stays `0.1-demo` for now. The policy change is recorded in the comments of `config/rules.yaml`. The version bump is deferred to the rule-set split (Phases 2/3), because `pipeline/ingest.py` hard-codes `0.1-demo` and the change would touch about ten files.

## Result shape (all three implementations)

```
{ plan, alternatives, reason, skipped, stabilise_option }
stabilise_option = null | { hospital_id, seconds, metres, from: null, status: "requires_protocol", transfer: PlanLeg (validated h2h leg to the plan hospital) }
```

Implementations that must match: `packages/engine/src/select.ts`, `pipeline/select.py`, `contracts/vectors/reference_select.py`. Parity is checked by `tests/parity/select_parity.json` and `tests/python/test_select_parity_cases.py`.

## Rule files

`config/rules.yaml` stays a single engine-facing file for now. Its sections map to the rule sets in section 4 of the product spec (`thresholds` to scene and routing, `destination` to referral, `required_capabilities` to care requirements). Splitting into separate files is Phase 2 or 3 work, once the capability schema exists. Splitting earlier would add files without changing behaviour.

## Not in this step

- Capability-first matching (needs per-hospital capability data and a schema decision).
- Routing changes (OSRM baseline unchanged).
- Frontend changes. The frozen helper tests should pass again, because they expect H001 first for P0420F.

## Frontend changes to record for later

- `reason.L1_NEAREST` label (replaces `reason.L1_WITHIN_RANGE`).
- Show `stabilise_option` as a labelled option, marked "requires professional decision", with its transfer time.
- Show "no Level 1 found" for the `NO_L1_FOUND` fallback.
