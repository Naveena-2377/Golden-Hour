"""OWNER: M3 (M3-02). Starter: creates the DB from the schema and installs the sample pack.
TODO(M3): insert sample hospitals, corridor, rule_set 0.1-demo, admin and reviewer users (bcrypt)."""
import pathlib, shutil, sqlite3

ROOT = pathlib.Path(__file__).resolve().parents[1]
db = ROOT / "data/out/golden.db"; db.parent.mkdir(parents=True, exist_ok=True)
if db.exists(): db.unlink()
con = sqlite3.connect(db); con.executescript((ROOT / "db/schema.sql").read_text()); con.commit(); con.close()
pk = ROOT / "data/out/packs/corridor-x"; pk.mkdir(parents=True, exist_ok=True)
shutil.copy(ROOT / "contracts/fixtures/pack.sample.json", pk / "2026.12.1.json")
shutil.copy(ROOT / "contracts/fixtures/manifest.sample.json", pk / "manifest.json")
print("seeded", db)
