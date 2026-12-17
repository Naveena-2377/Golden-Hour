# M2 Pipeline Performance and Optimization Record (Task 15)

This record covers reproducible offline measurements for the Python pipeline
and offline checks for the shared selection/snapping algorithms.  All timings
below are **host measurements on synthetic modelled data**, not real M1
corridor/hospital data and not measured road-network travel times.  The
low-cost Android phone decision-latency benchmark remains blocked on M4.

## Reproducing

```powershell
# Full synthetic benchmark (JSON report; use --pretty for readable output).
.venv\Scripts\python -m tests.python.benchmark_pipeline

# Performance, determinism and offline regression tests.
.venv\Scripts\python -m pytest tests\python\test_performance.py -q

# Offline selection/snapping checks in the TypeScript engine.
pnpm --filter engine test -- test/offline.test.ts
```

The benchmark writes only into a temporary workspace unless `--workspace` is
passed.  It never contacts OSRM, the network or M1 production data: routing
uses an injected deterministic in-memory transport.  The synthetic 100 km
corridor has 100 demand points per direction (200 total) and 20 hospitals
(4 Level 1, 8 Level 2, 8 Level 3; every third privately owned).  Synthetic
transport times are modelled as `haversine_metres * 1.25 / 11.5` seconds,
rounded to 0.1 s; these are placeholder assumptions for exercising the
pipeline, not road-network measurements.

Environment for the recorded run: Windows 10 (`Windows-10-10.0.26300-SP0`),
CPython 3.11.9, SQLite 3.45.1; TypeScript checks on Node 24.22.3 / Vitest
1.6.1.

## Workload and measured results

Single clean recorded run after optimization; host timings vary by a few
milliseconds between runs (repeated runs were in the same order of magnitude).

| Measurement | Baseline | After optimization |
| --- | ---: | ---: |
| Routing execution (`run_routing`, incl. DB writes) | 0.1727 s | 0.1074 s |
| OSRM synthetic transport work inside routing | — | 0.0188 s |
| Top-level matrix calls (`client.matrix`) | 2 | 2 |
| HTTP `/table` requests through `OSRMTableClient` | 5 | 5 |
| Matrix cells requested (sources x destinations) | 4,400 | 4,400 |
| Stored `travel` / `hospital_travel` rows | 4,000 / 380 | 4,000 / 380 |
| Unreachable travel / hospital-travel rows | 0 / 0 | 0 / 0 |
| Red/day gap compute read median (200 points) | 156.67 ms | 70.13 ms |
| Red/day gap compute + DB write | 0.1546 s | 0.0781 s |
| All six category/period gap collections (+ DB writes) | 1.0813 s | 0.4634 s |
| Isolated SQLite write probe (4,381 rows) | 0.0374 s | 0.0373 s |
| SQLite read of 4,000 `travel` rows (median) | 7.99 ms | 8.52 ms |
| Pack build (validate + pruning report + atomic publish) | 0.9165 s | 0.4654 s |
| Pack raw JSON bytes | 80,610 | 80,610 |
| Pack gzip bytes (`mtime=0`) | 13,995 | 13,995 |
| Compression ratio (gzip / raw) | 0.1736 | 0.1736 |
| Selection median (1,200 calls on generated 200-point pack) | 0.1706 ms | 0.1095 ms |
| Selection p95 | 0.2569 ms | 0.2763 ms |
| Selection max | 1.0435 ms | 1.5891 ms |

Selection median and p95 are far below the **<100 ms** Python/desktop target
(max observed under 2 ms); the generated pack also remains far below the
`<500,000` byte raw and compressed pack budgets.  Pack sizes and digests are
identical before and after optimization.

### Routing request batching

`run_routing` makes two top-level matrix calls (demand points -> hospitals and
hospitals -> hospitals).  `OSRMTableClient` splits around
`max_locations = 100`:

| Request | Coordinates sent | Sources | Destinations |
| ---: | ---: | ---: | ---: |
| 1–4 | 70 | 50 | 20 |
| 5 | 40 | 20 | 20 |

Each request stays within the 100-coordinate limit; total requested matrix
cells are 4,400 (4,000 travel + 400 hospital pairs including self cells, with
380 off-diagonal hospital-travel rows stored).

### Database query plans and write/read cost

Measured with `EXPLAIN QUERY PLAN` on the synthetic database:

- `gap_result` lookup by `(run_id, category, period)` uses
  `idx_gap_lookup` (`SEARCH ... USING INDEX`).
- `travel` and `hospital_travel` reads by `run_id` are table scans; at 4,000 /
  380 rows the measured read cost is ~8 ms / well under 1 ms respectively.
- Hospital gate validation uses the hospital primary-key index, a source
  primary-key lookup, and the designation hospital index.  The pack validation
  gate loop was left simple; 20 hospital lookups are not a measured bottleneck.
- No schema or index changes were made (schema ownership is outside M2).

## Optimizations applied (and rejected complexity)

Only simple changes targeting measured hotspots were applied; no complex
spatial index or runtime cache was added.

1. **`pipeline/pack.py` candidate pruning loop**: travel rows are grouped by
   demand point once instead of rescanning the entire run matrix for every
   point (removed O(points x travel-rows) scanning; for the benchmark this
   avoids ~800k dictionary iterations).
2. **`pipeline/pack.py` `compare_candidate_pruning`**: removed repeated
   `copy.deepcopy` of points/pack-view/exceptions around `select()`.  The
   selection engine is documented, implemented and tested as pure and
   non-mutating; inputs remain unchanged (tests assert this) and pruning
   comparison results/digest are identical.
3. **`pipeline/gap.py` `compute_gaps`**: emergency/category eligibility and
   staged stabilise/L1 destination lists are computed once per call rather
   than once per demand point; period-adjusted seconds are cached per distinct
   base duration inside one call; the staged travel-leg minimum is computed
   once per point and reused for the fixed 30/120 minute scenarios instead of
   traversing the same candidate pairs twice.  Formulas, rounding
   (half-away), tie-breaking and scenario constants are unchanged.

Deliberately not added: extra SQLite indexes, memoisation of selection or
snapping results, spatial search structures, or background caches.  Selection
is ~0.1 ms median, snapping is sub-millisecond, and DB access is already
millisecond-scale for the synthetic workload, so such complexity would not be
justified by these measurements.

## Result preservation evidence

The baseline and post-optimization benchmark reports produced identical
non-timing output for the synthetic workload:

- Red/day gap summary exact values (`total_km=200.0`, `km_with_gap=159.0`,
  `median_gap_min=10.733333`, `worst_gap_min=28.166667`, `km_over_10=103.0`,
  `km_over_20=53.0`, `km_over_30=0`) and all-six summary digest
  `1eb246cb8314af266c969cbfd038e1504bec7991f0d0b226db1df6f66e759b5d`.
- Pack SHA-256
  `8f69a8581e76c0c1056b59df147299d13173235c257ae5f596bf0b2f7387163a`,
  raw size 80,610 bytes, compressed size 13,995 bytes, and zero candidate
  pruning differences.
- Selection result digest
  `a0cc2198bf565e3f6826ca565c422a024eec1ee30fbb8e6d3ec74ad6b1182ab0`.
- Identical routing row counts, request stats, matrix cells and unreachable
  counts.

`tests/python/test_performance.py` asserts the deterministic values,
under-100 ms selection target, pack size budgets, request bounds, exact seeded
gap summary and reproducibility of digests across two independent synthetic
runs.  Verification before commit: `pytest tests/python -q` -> 414 passed
(1 pre-existing Starlette deprecation warning); `pnpm --filter engine test`
-> 7 files / 270 tests passed; `pnpm --filter engine typecheck` clean; `ruff
check` clean on changed Python files.

## Offline selection and snapping

- Python: `tests/python/test_performance.py` disables `urllib.request.urlopen`
  and `socket.create_connection`, checks repeated `select()` results on the
  contract fixture pack are identical and that neither the pack nor point nor
  exceptions are mutated.
- Benchmark routing/selection uses the injected synthetic transport and
  temporary SQLite database only; `test_performance.py` also disables network
  calls while running the full benchmark.
- TypeScript engine: `packages/engine/test/offline.test.ts` replaces
  `globalThis.fetch` with a throwing function and verifies `select()` and
  `snapToPoint()` return deterministic results without network access.
  Host measurements on the small contract fixture (only 2 demand points) were
  ~0.013 ms median / 0.051 ms p95 for selection and ~0.009 ms median /
  0.028 ms p95 for snapping across 2,000 / 1,000 calls; the test asserts a
  generous <100 ms p95 target to avoid flakiness.

## Limitations and blocked work

- Low-cost Android phone decision latency (PRD/architecture target <100 ms)
  requires M4 device benchmarking; not measured here.
- Synthetic modelled durations/distances are not real OSRM road timings and do
  not validate M1 corridor/hospital coverage.  Real corridor routing checks
  remain blocked on M1 data.
- TypeScript timing above uses the tiny contract fixture pack, not the 200-point
  generated pack measured in Python; both implement the same frozen algorithm
  and parity vectors.
- Host timing numbers fluctuate with CPU load and filesystem state; assertions
  in tests use generous thresholds and deterministic digests rather than tight
  timing bounds.
