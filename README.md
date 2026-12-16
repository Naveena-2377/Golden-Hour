# Golden Hour

Road-crash emergency support for Tamil Nadu: an offline-first **helper app** (tap, answer a few questions, get a suggested hospital, 108/112 always one tap away) and a **Gap Map** dashboard showing the extra travel time to a suitably designated trauma centre, per kilometre of a highway corridor.

> **DEMO / prototype.** Not for real emergencies. It supports 108 and official protocol; it does not dispatch, diagnose or claim availability. Clinical text is unapproved until a named clinician signs off.

## Read first
1. `docs/01_PRD.md` what and why, frozen decisions FD-1..FD-14
2. `docs/02_ARCHITECTURE.md` design and normative algorithms
3. `docs/05_API_CONTRACT.md` + `contracts/` the contract everyone builds against
4. **`docs/todo/`** your personal to-do list: `M1_TODO.md` (data, rules, clinical), `M2_TODO.md` (routing, gap, engine), `M3_TODO.md` (backend, admin, platform), `M4_TODO.md` (frontend)
5. `docs/06_TEAM_SPLIT.md` timeline and cut list

## Quick start
```bash
corepack enable && pnpm install        # TypeScript workspaces
python -m venv .venv && source .venv/bin/activate && pip install -e ".[dev]"
cp .env.example .env
python scripts/seed.py                 # creates data/out/golden.db and installs the sample pack
uvicorn api.main:app --reload          # API on :8000  (GET /v1/health)
pnpm --filter helper dev               # helper on :5173 (uses the bundled sample pack, no server needed)
pnpm --filter dashboard dev            # dashboard on :5174
pnpm -r test && pytest                 # engine vectors + python vectors + api health
```

## Already working in this skeleton
- `packages/engine`: `triage()`, `select()`, exception filter, a starter `snapToPoint()`. Passes all shared vectors (24 tests).
- `pipeline/select.py`: Python reference `select()`, passes the same vectors.
- `api/main.py`: FastAPI app with `/v1/health` and CORS. Other routes are stubs (M3).
- `web/helper`: Vite + React + PWA plugin, builds, bundled sample pack in `public/packs/`.
- `web/dashboard`: Vite + React + Leaflet scaffold, builds.
- `db/schema.sql` = `api/migrations/001_init.sql` (validated SQLite schema).
- CI (`.github/workflows/ci.yml`), `CODEOWNERS` (replace `@m1..@m4` with usernames), PR template.

## Rules of the repo
- Work only in your own folders (see `CODEOWNERS`). `contracts/` and `docs/` change only by a PR labelled `contract-change` with all four approving.
- `main` always runs the demo. Small PRs, one reviewer from another member.
- All sample data in `contracts/fixtures/` is **synthetic**. Never present it as real.
- No generative AI in the decision path. No personal data or raw GPS in logs.
- Never remove the DEMO banner or the 108/112 bar without all four agreeing.
