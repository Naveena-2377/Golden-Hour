# Node test baseline (engine, helper, dashboard)

Date: 2026-12-19
Branch: feature/member-2

## Environment

- Node: v24.22.3 (CI uses Node 20, see below)
- pnpm: 9.12.0 (`/c/npm-global/pnpm`, matches `packageManager` in root `package.json`)
- OS: Windows 11 Home Single Language 10.0.26300, Git Bash
- Note: `npx` is blocked in this shell by an NVM security check (NVM4306), so TypeScript was invoked directly from `web/helper/node_modules/typescript/bin/tsc` (v5.9.3).

## Commands run

| Step | Command | Exit | Wall time |
|---|---|---|---|
| Install | `pnpm install --frozen-lockfile` | 0 | 3.5s |
| Engine tests | `pnpm --filter engine test` | 0 | 9s |
| Helper tests | `pnpm --filter helper test` | 0 | 24s |
| Dashboard tests | `pnpm --filter dashboard test` | 0 | 3s |
| Helper build (CI step) | `pnpm --filter helper build` | 0 | 30s |
| Dashboard build (CI step) | `pnpm --filter dashboard build` | 0 | 9s |
| Typecheck | `node web/helper/node_modules/typescript/bin/tsc --noEmit --strict contracts/v2/api.types.ts` | 0 | - |

Install note: the lockfile was up to date, so no regeneration was needed and no lockfile or `package.json` change was made. Output reported "Already up to date" because `node_modules` already existed from an earlier run, so this was not a from-scratch install.

## Results per package

| Package | Test files | Tests | Result | Vitest duration |
|---|---|---|---|---|
| engine | 8 passed / 8 | 276 passed / 276 | PASS (exit 0) | 2.74s |
| helper | 7 passed / 7 | 70 passed / 70 | PASS (exit 0) | 20.13s |
| dashboard | 1 passed / 1 | 8 passed / 8 | PASS (exit 0) | 0.74s |

Build and typecheck:

| Check | Result |
|---|---|
| helper `vite build` (incl. `tsc --noEmit`) | PASS, PWA generateSW, 12 precache entries |
| dashboard `vite build` (incl. `tsc --noEmit`) | PASS, built in 3.12s |
| `contracts/v2/api.types.ts` with `--strict` | PASS, no diagnostics |

## Known failures

None. All test scripts exited 0.

Non-failure output: helper's `test/store.test.ts` prints a `stderr` line for "emit() drops a payload carrying coordinates". This is the test's own expected log for the privacy check, not an error.

## CI comparison (`.github/workflows/ci.yml`, job `engine`, which runs all Node steps)

Steps in CI: checkout, `pnpm/action-setup@v4`, `actions/setup-node@v4` (node 20, pnpm cache), `pnpm install`, `pnpm --filter engine test`, `pnpm --filter helper test`, `pnpm --filter dashboard test`, `pnpm --filter helper build`, `pnpm --filter dashboard build`.

- Commands match what was run locally.
- Install step: CI runs `pnpm install` without `--frozen-lockfile`. pnpm defaults to frozen in CI, so this is equivalent when the lockfile is current, which it is.
- Node version differs: CI uses 20, local run used 24.22.3. Not yet verified on Node 20. Worth running once to confirm.
- The job is named `engine` but runs every Node package; cosmetic only.
- No obvious failure reason found in the Node job.

## Not run

- Playwright e2e (`pnpm e2e`, config `tests/e2e/playwright.config.ts`). Needs browsers. `pnpm e2e:install` (Chromium download with system deps) was not run because it is not quick.
- Python job in CI (`contracts/vectors/reference_select.py`, `pytest tests/python tests/contracts_v2 tests/core_v2`). Out of scope for this task.
- Root `pnpm test` (`pnpm -r test`) as a single command. Each package was run separately instead.
- Engine `typecheck` script (`tsc --noEmit`). Not in CI and not requested.
- Node 20 run to match CI.
