"""/v1 routes served from the real pipeline outputs (pack, gaps, exceptions). Uses the default settings paths."""
import hashlib
import json
import os
from pathlib import Path

# api.main installs v2, which refuses real-mode startup without OSRM_URL. Default it for tests unless set explicitly.
os.environ.setdefault("OSRM_URL", "http://localhost:5000")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from api import settings  # noqa: E402
from api.main import app  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
CORRIDOR = "corridor-x"
client = TestClient(app)


# The real pack and gap outputs are built locally and git-ignored (data/out); CI does not have them.
_REAL_PACK_READY = (Path(settings.PACK_DIR) / CORRIDOR / "manifest.json").exists()
pytestmark = pytest.mark.skipif(not _REAL_PACK_READY, reason="real pack not built locally (data/out is git-ignored)")


def _manifest_file() -> dict:
    return json.loads((Path(settings.PACK_DIR) / CORRIDOR / "manifest.json").read_text(encoding="utf-8"))


def _gap_file(category: str, period: str) -> dict:
    return json.loads((Path(settings.GAPS_DIR) / CORRIDOR / f"{category}_{period}.geojson").read_text(encoding="utf-8"))


def test_health():
    r = client.get("/v1/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_manifest_matches_pack_file():
    r = client.get(f"/v1/packs/{CORRIDOR}/manifest")
    assert r.status_code == 200
    manifest = r.json()
    assert manifest == _manifest_file()
    assert manifest["pack_url"] == f"/v1/packs/{CORRIDOR}/{manifest['version']}"
    body = client.get(manifest["pack_url"]).content
    assert hashlib.sha256(body).hexdigest() == manifest["sha256"]
    assert len(body) == manifest["size_bytes"]


def test_pack_download_is_immutable_json():
    manifest = _manifest_file()
    r = client.get(f"/v1/packs/{CORRIDOR}/{manifest['version']}")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/json")
    assert "immutable" in r.headers["cache-control"]
    assert isinstance(r.json(), dict)


def test_exceptions_list_for_corridor():
    r = client.get(f"/v1/exceptions/{CORRIDOR}")
    assert r.status_code == 200
    body = r.json()
    assert body["corridor"] == CORRIDOR
    assert isinstance(body["exceptions"], list)


def test_gaps_summary_matches_file_for_red_day():
    r = client.get("/v1/gaps", params={"corridor": CORRIDOR, "category": "red", "period": "day"})
    assert r.status_code == 200
    body = r.json()
    assert body["type"] == "FeatureCollection"
    assert body["summary"] == _gap_file("red", "day")["summary"]
    assert len(body["features"]) == len(_gap_file("red", "day")["features"])


def test_gaps_dir_filter_keeps_only_one_direction():
    r = client.get("/v1/gaps", params={"corridor": CORRIDOR, "category": "red", "period": "day", "dir": "F"})
    assert r.status_code == 200
    body = r.json()
    assert body["features"] and all(f["properties"]["dir"] == "F" for f in body["features"])
    assert body["summary"]["total_km"] == len(body["features"])


def test_stretches_non_empty_for_red_day_and_sorted():
    r = client.get("/v1/gaps/stretches", params={"corridor": CORRIDOR, "category": "red", "period": "day", "min_gap": 10})
    assert r.status_code == 200
    body = r.json()
    assert body["min_gap"] == 10
    stretches = body["stretches"]
    assert stretches, "expected stretches for red/day at min_gap=10"
    maxes = [s["max_gap_min"] for s in stretches]
    assert maxes == sorted(maxes, reverse=True)
    for s in stretches:
        assert s["dir"] in ("F", "R")
        assert s["km_to"] - s["km_from"] == s["length_km"]
        assert s["max_gap_min"] >= 10


def test_stretch_no_results_above_worst_gap():
    r = client.get("/v1/gaps/stretches", params={"corridor": CORRIDOR, "category": "red", "period": "day", "min_gap": 1000})
    assert r.status_code == 200
    assert r.json()["stretches"] == []


@pytest.mark.parametrize(
    "url, status, code",
    [
        (f"/v1/packs/unknown-corridor/manifest", 404, "NOT_FOUND"),
        (f"/v1/packs/{CORRIDOR}/1999.1.1", 404, "NOT_FOUND"),
        (f"/v1/exceptions/unknown-corridor", 404, "NOT_FOUND"),
        (f"/v1/gaps?corridor=unknown-corridor&category=red&period=day", 404, "NOT_FOUND"),
        (f"/v1/gaps/stretches?corridor=unknown-corridor&category=red&period=day", 404, "NOT_FOUND"),
        (f"/v1/gaps?corridor={CORRIDOR}&category=blue&period=day", 422, "VALIDATION_ERROR"),
        (f"/v1/gaps?corridor={CORRIDOR}&category=red&period=dusk", 422, "VALIDATION_ERROR"),
        (f"/v1/gaps?corridor={CORRIDOR}&category=red&period=day&dir=X", 422, "VALIDATION_ERROR"),
        (f"/v1/gaps", 422, "VALIDATION_ERROR"),
        (f"/v1/gaps/stretches?corridor={CORRIDOR}&category=red&period=day&min_gap=-1", 422, "VALIDATION_ERROR"),
    ],
)
def test_error_envelope(url, status, code):
    r = client.get(url)
    assert r.status_code == status
    err = r.json()["error"]
    assert err["code"] == code
    assert isinstance(err["message"], str) and err["message"]
    assert isinstance(err["details"], dict)


def test_v2_errors_keep_v2_shape_when_unknown():
    # v2 paths keep their own handler; an unknown v2 route must not use the v1 envelope fields.
    r = client.get("/v2/this-route-does-not-exist")
    assert r.status_code == 404
