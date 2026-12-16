"""OWNER: M3 (M3-10). Writes contracts/openapi.json from the FastAPI app; CI fails if it differs from the committed copy."""
import json, pathlib
from api.main import app
pathlib.Path("contracts/openapi.json").write_text(json.dumps(app.openapi(), indent=2))
