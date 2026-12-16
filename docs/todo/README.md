# Team to-do (4 members)

Each file is a personal checklist: **start here → tasks by day → handoffs → done when → do not**. Tick boxes in the file as you go (commit the tick). Task IDs (M1-01...) match `docs/06_TEAM_SPLIT.md`.

| File | Member | Role |
|---|---|---|
| `M1_TODO.md` | M1 | Data, rules, Tamil/English text, clinical liaison, field tests |
| `M2_TODO.md` | M2 | OSRM routing, gap engine, decision engine, pack builder |
| `M3_TODO.md` | M3 | Backend API, database, admin pages, deployment, CI |
| `M4_TODO.md` | M4 | Helper PWA and dashboard map |

## Day 0 (everyone, ~3 hours, together)
- [ ] Read `docs/01_PRD.md` sections 5, 7, 19 and `docs/05_API_CONTRACT.md`
- [ ] Confirm FD-1..FD-14 out loud. **Pick the corridor (FD-1).** Write it in `config/corridor.yaml`
- [ ] Put real GitHub usernames in `.github/CODEOWNERS`; enable branch protection on `main` (PR + 1 review)
- [ ] Everyone runs the Quick start in the root `README.md` and sees green tests
- [ ] Create GitHub issues from your TODO file (one per task ID) and assign them

## Handoff board (who gives what to whom)
| From | To | What | Until then use | Due |
|---|---|---|---|---|
| M1 | M2 | `data/curated/hospitals.csv` draft (≥10 real coordinates) | any 10 real TN hospital coordinates | D1 noon |
| M1 | M2 | checked hospitals + `demand_point` rows | draft | D2 |
| M1 | M4 | `en.json` complete, `ta.json` translated | M4's own key list | D2 |
| M2 | M3 | `gap_result` rows, real pack file, `run` row | `scripts/seed.py` + fixtures | D2 |
| M2 | M4 | `select()`, `snapToPoint()` hardened | starters in `packages/engine` | D1 end |
| M3 | M4 | `/packs`, `/exceptions`, `/events`, `/alerts/mock` live | bundled pack + mocks | D1 end |
| M3 | M4 | `/gaps`, `/gaps/stretches` live | `contracts/fixtures/gaps.sample.geojson` | D2 |
| M1 | all | `ta.json` + clinician feedback | draft labels | D3 |

## Checkpoints
- **End D1 "contract smoke":** every module is green on fixtures; helper completes the full flow offline on the sample pack.
- **End D2:** real pack v0 published through the API.
- **End D3 integration:** helper on real pack, dashboard on real gaps, exception demo works end to end.
- **Start D4: feature freeze.** Only fixes.
- **D5:** demo rehearsal twice, flight-mode test on a real phone, submit.

If time runs short, cut using `docs/06_TEAM_SPLIT.md` section 7. Never cut 108/112, verification warnings, the DEMO banner, shared vectors, offline flow.
