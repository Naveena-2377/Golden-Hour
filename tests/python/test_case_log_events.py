"""POST /v1/events: contract behaviour (idempotent on case_id and seq, privacy refusal, 400 for bad batches)."""
import sqlite3

import pytest
from fastapi.testclient import TestClient

from api import settings
from api.main import app

CASE = "3f0c7e2e-6e0b-4b8e-9d62-9f2b8a1c0a11"


def _batch(events):
    return {"case_id": CASE, "pack_version": "2026.12.1", "rules_version": "0.1-demo", "events": events}


@pytest.fixture()
def case_log(tmp_path, monkeypatch):
    path = tmp_path / "case-log.db"
    monkeypatch.setattr(settings, "CASE_LOG_DB_PATH", path)
    return path


def _rows(path):
    if not path.exists():
        return []
    with sqlite3.connect(str(path)) as conn:
        try:
            return conn.execute("SELECT case_id, seq, type, payload FROM case_event ORDER BY seq").fetchall()
        except sqlite3.OperationalError:  # table is created on first write; no write means no rows
            return []


def test_batch_is_accepted_then_duplicates_are_ignored(case_log):
    client = TestClient(app)
    events = [
        {"seq": 1, "ts": "2026-12-26T10:00:01Z", "type": "session_start", "payload": {"lang": "ta"}},
        {"seq": 2, "ts": "2026-12-26T10:00:02Z", "type": "location_fixed", "payload": {"point_id": "P0420F", "accuracy_bucket": "lt50"}},
    ]
    first = client.post("/v1/events", json=_batch(events))
    assert first.status_code == 202
    assert first.json() == {"accepted": 2, "duplicates": 0}
    again = client.post("/v1/events", json=_batch(events))
    assert again.status_code == 202
    assert again.json() == {"accepted": 0, "duplicates": 2}
    assert len(_rows(case_log)) == 2


def test_personal_or_location_keys_are_refused_and_nothing_is_stored(case_log):
    client = TestClient(app)
    bad = [{"seq": 1, "ts": "2026-12-26T10:00:01Z", "type": "answer", "payload": {"q": "Q1", "nested": {"Latitude": 12.9}}}]
    resp = client.post("/v1/events", json=_batch(bad))
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "PRIVACY_REJECTED"
    assert _rows(case_log) == []


def test_malformed_batch_is_400_so_the_client_drops_it(case_log):
    client = TestClient(app)
    resp = client.post("/v1/events", json={"case_id": CASE, "pack_version": "1", "rules_version": "1", "events": []})
    assert resp.status_code == 400
    assert resp.json()["error"]["code"] == "VALIDATION_ERROR"
    assert _rows(case_log) == []


def test_unknown_event_type_is_refused(case_log):
    client = TestClient(app)
    resp = client.post("/v1/events", json=_batch([{"seq": 1, "ts": "2026-12-26T10:00:01Z", "type": "free_text", "payload": {}}]))
    assert resp.status_code == 400
    assert _rows(case_log) == []
