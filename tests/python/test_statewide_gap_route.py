"""GET /v2/gaps/statewide: serves only the labelled local output, otherwise the 503 envelope (WS6)."""

from __future__ import annotations

import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.v2.errors import register_exception_handlers
from api.v2.routes import gaps_statewide


def _app() -> TestClient:
    app = FastAPI()
    app.include_router(gaps_statewide.router)
    register_exception_handlers(app)
    return TestClient(app)


def test_missing_output_is_explicit_503_not_configured(tmp_path, monkeypatch):
    monkeypatch.setenv("STATEWIDE_GAP_PATH", str(tmp_path / "absent.geojson"))
    response = _app().get("/v2/gaps/statewide")
    assert response.status_code == 503
    body = response.json()["error"]
    assert body["code"] == "PROVIDER_UNAVAILABLE"
    assert "not built" in body["message"]


def test_unlabelled_output_is_refused(tmp_path, monkeypatch):
    path = tmp_path / "statewide_gaps.geojson"
    path.write_text(json.dumps({"type": "FeatureCollection", "features": []}), encoding="utf-8")
    monkeypatch.setenv("STATEWIDE_GAP_PATH", str(path))
    response = _app().get("/v2/gaps/statewide")
    assert response.status_code == 503
    assert "not labelled" in response.json()["error"]["message"]


def test_labelled_output_is_served_as_is(tmp_path, monkeypatch):
    doc = {"type": "FeatureCollection", "label": "MOCK RULE, NOT CLINICAL", "features": [],
           "summary": {"evaluated_points": 0}, "meta": {}}
    path = tmp_path / "statewide_gaps.geojson"
    path.write_text(json.dumps(doc), encoding="utf-8")
    monkeypatch.setenv("STATEWIDE_GAP_PATH", str(path))
    response = _app().get("/v2/gaps/statewide")
    assert response.status_code == 200
    assert response.json()["label"] == "MOCK RULE, NOT CLINICAL"
    assert response.headers["cache-control"] == "no-store"


def test_route_is_included_in_v2_router_source():
    from pathlib import Path

    source = (Path(__file__).resolve().parents[2] / "api/v2/router.py").read_text(encoding="utf-8")
    assert "gaps_statewide" in source
