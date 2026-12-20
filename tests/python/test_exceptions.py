"""Hospital capability exception behavior and cross-language scenarios (M2-04).

Python's exception filter lives in pipeline/select.py; these tests mirror the
TypeScript exceptions.test.ts cases and verify the frozen active-interval
semantics: from_ts <= now < until_ts.
"""

from __future__ import annotations

import copy
import json
import pathlib
from typing import Any

import pytest

from pipeline.select import SelectionInputError, select

ROOT = pathlib.Path(__file__).resolve().parents[2]
PACK_PATH = ROOT / "contracts" / "fixtures" / "pack.sample.json"
PACK = json.loads(PACK_PATH.read_text(encoding="utf-8"))
NOW = "2026-12-16T10:00:00Z"


def _pack() -> dict[str, Any]:
    return copy.deepcopy(PACK)


def _point(pack: dict[str, Any], point_id: str = "P0420F") -> dict[str, Any]:
    return next(point for point in pack["points"] if point["id"] == point_id)


def _select(
    pack: dict[str, Any],
    *,
    colour: str = "red",
    point_id: str = "P0420F",
    exceptions: Any = None,
    now: str = NOW,
    period: str = "day",
) -> dict[str, Any]:
    return select(
        colour,
        _point(pack, point_id),
        pack,
        [] if exceptions is None else exceptions,
        now,
        period,
    )


def _exception(
    hospital_id: str,
    capability: str = "emergency",
    from_ts: str = "2026-12-16T00:00:00Z",
    until_ts: str = "2026-12-17T00:00:00Z",
    exception_id: int = 1,
) -> dict[str, Any]:
    return {
        "id": exception_id,
        "hospital_id": hospital_id,
        "capability": capability,
        "from_ts": from_ts,
        "until_ts": until_ts,
    }


def test_active_relevant_exception_skips_hospital():
    result = _select(_pack(), exceptions=[_exception("H002", "ct")])
    assert result["reason"] == "L1_NEAREST"
    assert result["plan"] == [
        {"hospital_id": "H001", "seconds": 1320, "metres": 18400, "from": None}
    ]
    assert result["alternatives"] == ["H003", "H004"]
    assert result["stabilise_option"]["hospital_id"] == "H003"
    assert result["skipped"] == [
        {"hospital_id": "H002", "capability": "ct", "until_ts": "2026-12-17T00:00:00Z"}
    ]


def test_exception_is_active_exactly_at_from_ts_and_inactive_exactly_at_until_ts():
    active = _exception("H002", "ct", "2026-12-16T10:00:00Z", "2026-12-16T11:00:00Z")
    assert len(_select(_pack(), exceptions=[active], now="2026-12-16T10:00:00Z")["skipped"]) == 1

    inactive = _exception("H002", "ct", "2026-12-16T09:00:00Z", "2026-12-16T10:00:00Z")
    assert _select(_pack(), exceptions=[inactive], now="2026-12-16T10:00:00Z")["skipped"] == []


def test_future_and_expired_exceptions_are_ignored():
    future = _exception("H002", "ct", "2026-12-16T10:00:01Z", "2026-12-16T11:00:00Z")
    expired = _exception("H002", "ct", "2026-12-16T08:00:00Z", "2026-12-16T09:59:59Z")
    assert _select(_pack(), exceptions=[future])["skipped"] == []
    assert _select(_pack(), exceptions=[expired])["skipped"] == []


def test_irrelevant_capability_exception_is_ignored_for_yellow():
    result = _select(_pack(), colour="yellow", exceptions=[_exception("H002", "ct")])
    assert result["skipped"] == []
    assert result["reason"] == "PREFERRED"
    assert result["plan"][0]["hospital_id"] == "H002"


def test_multiple_exceptions_for_one_hospital():
    # First matching record is future; the later active relevant record applies.
    result = _select(
        _pack(),
        exceptions=[
            _exception("H002", "emergency", "2026-12-16T12:00:00Z", "2026-12-16T13:00:00Z", 1),
            _exception("H002", "ct", "2026-12-16T00:00:00Z", "2026-12-17T00:00:00Z", 2),
        ],
    )
    assert result["skipped"] == [
        {"hospital_id": "H002", "capability": "ct", "until_ts": "2026-12-17T00:00:00Z"}
    ]

    # An active irrelevant capability does not hide a later relevant exception.
    result = _select(
        _pack(),
        colour="yellow",
        exceptions=[
            _exception("H002", "ct", "2026-12-16T00:00:00Z", "2026-12-16T11:00:00Z", 1),
            _exception("H002", "emergency", "2026-12-16T00:00:00Z", "2026-12-16T12:00:00Z", 2),
        ],
    )
    assert result["skipped"] == [
        {"hospital_id": "H002", "capability": "emergency", "until_ts": "2026-12-16T12:00:00Z"}
    ]


def test_first_active_relevant_exception_wins_when_several_active():
    result = _select(
        _pack(),
        exceptions=[
            _exception("H002", "ct", "2026-12-16T00:00:00Z", "2026-12-16T11:00:00Z", 1),
            _exception("H002", "surgery", "2026-12-16T00:00:00Z", "2026-12-16T12:00:00Z", 2),
        ],
    )
    assert result["skipped"] == [
        {"hospital_id": "H002", "capability": "ct", "until_ts": "2026-12-16T11:00:00Z"}
    ]


def test_exception_for_unknown_hospital_is_ignored():
    baseline = _select(_pack(), exceptions=[])
    result = _select(_pack(), exceptions=[_exception("H999", "emergency")])
    assert result == baseline
    assert result["skipped"] == []


def test_duplicate_exception_records_skip_once_with_first_record_winning():
    first = _exception("H002", "ct", "2026-12-16T00:00:00Z", "2026-12-16T11:00:00Z", 1)
    duplicate = _exception("H002", "ct", "2026-12-16T00:00:00Z", "2026-12-16T12:00:00Z", 1)
    result = _select(_pack(), exceptions=[first, duplicate])
    assert result["skipped"] == [
        {"hospital_id": "H002", "capability": "ct", "until_ts": "2026-12-16T11:00:00Z"}
    ]


def test_every_candidate_excluded():
    pack = _pack()
    exceptions = [
        _exception(hid, "emergency", exception_id=index)
        for index, hid in enumerate(("H003", "H002", "H001", "H004"), start=1)
    ]
    result = _select(pack, colour="yellow", exceptions=exceptions)
    assert result == {
        "plan": [],
        "alternatives": [],
        "reason": "NONE",
        "stabilise_option": None,
        "skipped": [
            {
                "hospital_id": hid,
                "capability": "emergency",
                "until_ts": "2026-12-17T00:00:00Z",
            }
            for hid in ("H003", "H002", "H001", "H004")
        ],
    }


def test_empty_or_unavailable_exception_data_does_not_invent_exclusions():
    result = _select(_pack(), exceptions=[])
    assert result["skipped"] == []
    assert result["reason"] == "L1_NEAREST"


def test_stale_cached_exception_data_is_ignored():
    stale = _exception("H002", "ct", "2026-12-10T00:00:00Z", "2026-12-11T00:00:00Z")
    assert _select(_pack(), exceptions=[stale], now=NOW)["skipped"] == []


def test_device_clock_skew_uses_supplied_now():
    pack = _pack()
    exception = _exception("H002", "ct", "2026-12-16T00:00:00Z", "2026-12-17T00:00:00Z")
    assert len(_select(pack, exceptions=[exception], now=NOW)["skipped"]) == 1
    assert _select(pack, exceptions=[exception], now="2030-01-01T00:00:00Z")["skipped"] == []


@pytest.mark.parametrize(
    "now",
    [
        "2026-12-16T10:00:00Z",
        "2026-12-16T15:30:00+05:30",
        "2026-12-16T10:59:59Z",
    ],
)
def test_equivalent_timezone_representations_are_active(now):
    exception = _exception(
        "H002",
        "ct",
        "2026-12-16T15:30:00+05:30",  # 10:00Z
        "2026-12-16T16:30:00+05:30",  # 11:00Z
    )
    result = _select(_pack(), exceptions=[exception], now=now)
    assert result["skipped"] == [
        {
            "hospital_id": "H002",
            "capability": "ct",
            "until_ts": "2026-12-16T16:30:00+05:30",
        }
    ]


@pytest.mark.parametrize("now", ["2026-12-16T11:00:00Z", "2026-12-16T15:29:59+05:30"])
def test_equivalent_timezone_representations_are_inactive(now):
    exception = _exception(
        "H002",
        "ct",
        "2026-12-16T15:30:00+05:30",
        "2026-12-16T16:30:00+05:30",
    )
    assert _select(_pack(), exceptions=[exception], now=now)["skipped"] == []


def test_exception_inputs_are_not_mutated():
    pack = _pack()
    point = _point(pack)
    exceptions = [
        _exception("H002", "ct"),
        _exception("H003", "emergency", exception_id=2),
    ]
    pack_before = copy.deepcopy(pack)
    point_before = copy.deepcopy(point)
    exceptions_before = copy.deepcopy(exceptions)
    select("red", point, pack, exceptions, NOW, "day")
    assert pack == pack_before
    assert point == point_before
    assert exceptions == exceptions_before


@pytest.mark.parametrize(
    "exception",
    [
        {
            "hospital_id": "H002",
            "capability": "ct",
            "from_ts": "not-a-timestamp",
            "until_ts": "2026-12-17T00:00:00Z",
        },
        {
            "hospital_id": "H002",
            "capability": "ct",
            "from_ts": "2026-12-16T00:00:00Z",
            "until_ts": "not-a-timestamp",
        },
        {
            "hospital_id": "H002",
            "capability": "ct",
            "from_ts": "2026-12-17T00:00:00Z",
            "until_ts": "2026-12-16T00:00:00Z",
        },
        {
            "hospital_id": "H002",
            "capability": "ct",
            "from_ts": "2026-12-16T00:00:00Z",
            "until_ts": "2026-12-16T00:00:00Z",
        },
        {"hospital_id": "H002", "capability": "ct", "from_ts": "2026-12-16T00:00:00Z"},
        {
            "capability": "ct",
            "from_ts": "2026-12-16T00:00:00Z",
            "until_ts": "2026-12-17T00:00:00Z",
        },
        {
            "hospital_id": "H002",
            "from_ts": "2026-12-16T00:00:00Z",
            "until_ts": "2026-12-17T00:00:00Z",
        },
    ],
)
def test_malformed_exception_is_rejected(exception):
    with pytest.raises(SelectionInputError):
        _select(_pack(), exceptions=[exception])


@pytest.mark.parametrize("exceptions", [None, "bad", {}, 42])
def test_non_sequence_exceptions_are_rejected(exceptions):
    pack = _pack()
    with pytest.raises(SelectionInputError):
        select("red", _point(pack), pack, exceptions, NOW, "day")


def test_malformed_now_is_rejected():
    with pytest.raises(SelectionInputError):
        _select(_pack(), exceptions=[], now="not-a-timestamp")
