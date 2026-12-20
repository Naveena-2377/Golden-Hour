# Golden Hour v2: engineering decision log (2026-12-20)

Owner delegated decisions to the engineering lead on 2026-12-20. These rules and decisions apply until the owner or a clinical reviewer overrides them.

## Rules

1. **Clinical content stays restricted.** No first-aid instructions, no clinical classification, no treatment guidance, no LLM clinical text. Assessment and guidance return explicit `not_configured` until an approved rule exists.
2. **No autonomous destination decision.** `destination_authorized` is always false. A destination is chosen by the user or by a recorded EMS instruction. The referral engine withholds a primary recommendation until clinical rules are approved (fail closed).
3. **Real over demo.** Runtime paths use real data, the real OSRM road network and the real providers. Anything unavailable returns an explicit unavailable state. Nothing is simulated except the 108 and 112 calling simulation.
4. **Unknown is never absent.** Missing evidence is shown as unknown. Absence needs an explicit source statement.
5. **Evidence rows need a verbatim quote** from a saved snapshot, a high-confidence identity match, and a registered source with a retrieval date.
6. **Restricted data stays local.** Raw downloads, enriched overlays and release databases are git-ignored. Redistribution is recorded as unresolved.
7. **Frontend frozen.** No changes under `web/`.
8. **Each workstream is committed separately, after its tests pass.**

## Decisions

| # | Topic | Decision | Reason |
|---|---|---|---|
| D1 | Demo label on release and pack | Cleared (`demo=false`) on the release, manifest and validator. Unapproved rules are labelled `MOCK RULE, NOT CLINICAL` inside the pack. | Owner instruction. The rule label keeps clinical restriction visible without the demo flag. |
| D2 | Pack guard | Non-demo packs are allowed with unapproved rules, but only with the MOCK label. | Replaces the earlier refusal. Keeps the safety property that unapproved rules are never shown unlabelled. |
| D3 | Bystander first aid | Revised 2026-12-20 on owner instruction. Sourced cards only: text copied verbatim from downloaded published first-aid manuals, with source, date and hash. The in-app model selects a card from a closed list and never writes instruction text. Each card is labelled "published guidance, not clinically approved for this app". No matching card means an explicit unavailable state. | Owner decision. Grounding in published text and a closed-list selection keep model output out of the instructions themselves. |
| D4 | Hospital availability (beds, staff) | Not shown. The app states that no live availability source exists. | No source. Showing a number would be fabricated. |
| D5 | Way 1 (ambulance) | Candidates come from the referral service. Destination change needs a recorded instruction. | Spec section 5. |
| D6 | Way 2 (EMS-directed live navigation) | Requires recorded EMS advice and a confirmed destination. Otherwise 409. | Spec section 5, item 20. |
| D7 | No-ambulance self-transport | Separate path. The user picks a destination from current candidates; no EMS advice needed. Labelled `user_directed`, never `ems_confirmed`. OSRM route and ETA only. | Owner's fourth flow. EMS gate does not fit a non-EMS transport. |
| D8 | ETA when routing is down | Cached route with timestamp and "ETA unavailable". Never a straight-line ETA. | Spec section 5, item 22. |
| D9 | Capability enrichment with zero web rows | Accepted as an honest result. Trauma and emergency capability stays unknown until verified sources exist. | Government hosts were unreachable (DNS and timeouts). No stand-in data. |
| D10 | Statewide gap map | Computed on observed OSRM road times, labelled MOCK RULE, NOT CLINICAL. Output stays local. | No approved emergency designation field and no boundary file. |
| D11 | Live providers | `ENABLE_REAL_LLM=true` and `ENABLE_REAL_VOICE=true` in local `.env`. Keys are never printed or committed. | Owner authorisation. Live checks passed for English and Tamil. |
| D12 | Tamil and Tanglish prompt text | Shipped as draft wording, flagged as unreviewed by a native speaker. | No native reviewer exists in this build. |

## Open external dependencies

- Clinical approval of assessment, referral and guidance rules (owner or clinical reviewer).
- Redistribution terms for every data source.
- Verified hospital coordinates and a Tamil Nadu boundary file for the statewide figure.
- Reachable authoritative government sources for hospital capability evidence.
- Native-speaker review of Tamil and Tanglish text.
