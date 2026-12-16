# M2: Routing, gap engine, decision engine, packs

**You own:** `pipeline/routing.py|select.py|gap.py|whatif.py|pack.py|cli.py`, `packages/engine/src/select.ts|exceptions.ts|snap.ts`, `config/speeds.yaml` values, OSRM.
**You never touch:** `api/` (M3), `web/` (M4), `data/curated` (M1).

## Start here
- `packages/engine/src/select.ts` + `exceptions.ts` already pass all 7 vectors in `contracts/vectors/select.json`. `pipeline/select.py` (Python) passes the same via `tests/python/test_select_vectors.py`. **Harden, don't restart.**
- `snap.ts` is a starter (nearest point, off-corridor, accuracy, day/night). Direction handling is a TODO.
- Algorithms: `docs/02_ARCHITECTURE.md` section 9. Gap definition: `docs/01_PRD.md` section 12. Tables: `db/schema.sql` (`travel`, `hospital_travel`, `run`, `gap_result`, `pack_release`).

## D0
- [ ] **M2-01a** Start downloading the Geofabrik Tamil Nadu extract into `data/raw/osm/` (git-ignored). Prepare OSRM files (`osrm-extract`, `osrm-partition`, `osrm-customize` with the car profile).

## D1
- [ ] **M2-01b** `docker compose up osrm`; confirm `/route` works between two corridor points.
- [ ] **M2-04a** `snap.ts`: implement direction rule (use heading if moving; else set `ambiguous_direction` when F and R at the same km would give different suggestions). Add `packages/engine/test/snap.test.ts`: on-corridor, off-corridor (>1000 m), accuracy >500 m, night/day boundaries.
- [ ] **M2-03** Move reference code into clean `pipeline/select.py` (type hints, docstring), keep `tests/python/test_select_vectors.py` green.
- [ ] Tell M4 on D1 end that `select()`/`snapToPoint()` signatures are final (they are in `contracts/api.types.ts`; do not change them).

## D2
- [ ] **M2-02** `pipeline/routing.py`: OSRM `/table?annotations=duration,distance` for points × hospitals and hospital × hospital. Set start bearing per direction so U-turns across a median are not assumed. Include hospitals far beyond the corridor ends. Write `travel`, `hospital_travel`, `run`.
- [ ] Hand-check 10 random points against a map (record in `tests/field/routing_check.csv`).
- [ ] **M2-05** `pipeline/gap.py`: per point, category (red/yellow/green) and period (day/night): `emergency` = nearest `is_emergency` hospital; `suitable` per rules; `gap_min`. Write `gap_result`; produce `GapCollection` GeoJSON (see `contracts/fixtures/gaps.sample.geojson`) including summary (`median`, `worst`, `km_over_10/20/30`).
- [ ] **M2-06** `pipeline/pack.py` `build()`: keep the 3 nearest per (level, ownership) group per point; add `h2h`; embed rules; hash; `validate()` (size <500 KB, every hospital `coords_checked`, schema matches `Pack` type, ids match FD-9). Output `data/out/packs/{corridor}/{version}.json` + `manifest.json`. Refuse non-demo pack unless the rule set is approved.
- [ ] Hand M3 the `run`, `gap_result` and pack rows; hand M4 the real pack to replace `web/helper/public/packs/corridor-x.json`.

## D3
- [ ] **M2-09** Day/night multipliers in `config/speeds.yaml`, labelled as assumptions in pack and GeoJSON meta.
- [ ] **M2-08 (Tier B)** Fill `direct_sec`, `staged_sec_30`, `staged_sec_120` for Red.
- [ ] **M2-07 (Tier B)** `whatif.py`: `apply(changes)` (`set_level`, `restore_capability`), `diff()`; use the `travel` table only (no OSRM). Give M3 a function `run_whatif(request) -> WhatIfResponse`.
- [ ] Expose `stretches(collection, min_gap)` function for M3's `/gaps/stretches`.

## D4
- [ ] Use M1's road-leg results to set multipliers; rebuild pack as a new version.
- [ ] Validate 10 points by hand again after the final data.
- [ ] Confirm decision time < 100 ms in the helper on a low-cost Android phone (with M4).

## D5
- [ ] Freeze pack version for demo; rehearse rollback with M3.

## Done when
Both engines pass all vectors; gap GeoJSON matches the contract; pack < 500 KB and validated; the real pack loads in the helper and gives the same result as `pipeline/select.py` for the same inputs.

## Do not
Change function signatures or pack fields without a `contract-change` PR. Round differently in Python vs TypeScript (both use round-half-away; keep integer seconds). Present OSRM times as observed times.
