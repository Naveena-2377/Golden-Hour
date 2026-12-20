# Hospital source merge: quality summary

Counts only. Row data stays local under `data/statewide/staging/` (git-ignored). Produced by
`scripts/v2/merge_hospital_sources.py`. Licence status travels with every field; third-party capability
claims are unverified leads; operational status is unknown for all hospitals; coordinates are
source-listed, not verified.

## Per-source identity outcomes

| source | in scope | matched_high | review | unmatched |
|---|---|---|---|---|
| hf | 2397 | 93 | 612 | 1693 |
| nic | 6072 | 98 | 128 | 5846 |
| hdx | 12724 | 536 | 1900 | 10288 |
| vf | 633 | 4 | 17 | 613 |
| nk48 | 779 | 773 | 0 | 6 |

## Coverage

| metric | 779 trauma hospitals | statewide (2,569) |
|---|---|---|
| with_coordinates | 738 | 1110 |
| with_contact | 25 | 28 |
| with_nk48_or_taei | 779 | 773 |
| with_unverified_capability_lead | 157 | 160 |
| with_multi_source_overlap | 129 | 501 |
| with_multi_source_overlap_coordinate_confirmed | 121 | 121 |

## Licence gating

- Public projection includes only fields from public-eligible licences (open_licence_verified, attribution_share_alike).
- Release, NK48/TAEI, NIC, Virtue Foundation and knowledge-base data are permission_required_unresolved and do not reach the public projection.
