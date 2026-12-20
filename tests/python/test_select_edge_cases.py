"""Supplementary edge-case tests for the hardened Python select() engine (M2-03)."""

from __future__ import annotations

import copy
import json
import math
import pathlib

import pytest

from pipeline.select import SelectionInputError, select

ROOT = pathlib.Path(__file__).resolve().parents[2]
PACK_PATH = ROOT / "contracts" / "fixtures" / "pack.sample.json"
NOW = "2026-12-16T10:00:00Z"


@pytest.fixture()
def pack() -> dict:
    return json.loads(PACK_PATH.read_text(encoding="utf-8"))


def _point(pack: dict, point_id: str = "P0420F") -> dict:
    return next(point for point in pack["points"] if point["id"] == point_id)


def _run(
    pack: dict,
    *,
    colour: str = "red",
    point_id: str = "P0420F",
    exceptions: list | None = None,
    now: str = NOW,
    period: str = "day",
) -> dict:
    return select(
        colour,
        _point(pack, point_id),
        pack,
        [] if exceptions is None else exceptions,
        now,
        period,
    )


def _active_exception(
    hospital_id: str,
    capability: str = "emergency",
    from_ts: str = "2026-12-16T00:00:00Z",
    until_ts: str = "2026-12-17T00:00:00Z",
) -> dict:
    return {
        "id": 1,
        "hospital_id": hospital_id,
        "capability": capability,
        "from_ts": from_ts,
        "until_ts": until_ts,
    }


def test_empty_candidate_list_returns_none(pack):
    for colour in ("red", "yellow", "green"):
        _point(pack)["cands"] = []
        assert _run(pack, colour=colour) == {
            "plan": [],
            "alternatives": [],
            "reason": "NONE",
            "skipped": [],
            "stabilise_option": None,
        }


def test_only_one_candidate(pack):
    _point(pack)["cands"] = [["H001", 1320, 18400]]
    assert _run(pack, colour="red") == {
        "plan": [{"hospital_id": "H001", "seconds": 1320, "metres": 18400, "from": None}],
        "alternatives": [],
        "reason": "L1_NEAREST",
        "skipped": [],
        "stabilise_option": None,
    }

    _point(pack)["cands"] = [["H002", 480, 6000]]
    assert _run(pack, colour="yellow") == {
        "plan": [{"hospital_id": "H002", "seconds": 480, "metres": 6000, "from": None}],
        "alternatives": [],
        "reason": "PREFERRED",
        "skipped": [],
        "stabilise_option": None,
    }


def test_missing_preferred_hospital_group_falls_back(pack):
    # Preferred levels (2,3) absent, but a government hospital exists -> pick it.
    _point(pack)["cands"] = [["H001", 1320, 18400]]
    result = _run(pack, colour="yellow")
    assert result["reason"] == "PREFERRED"
    assert [leg["hospital_id"] for leg in result["plan"]] == ["H001"]
    assert result["alternatives"] == []

    # No government hospital at all -> fall back to the nearest candidate.
    _point(pack)["cands"] = [["H003", 300, 3500]]
    result = _run(pack, colour="yellow")
    assert result["reason"] == "PREFERRED"
    assert [leg["hospital_id"] for leg in result["plan"]] == ["H003"]
    assert result["alternatives"] == []


def test_all_candidates_excluded(pack):
    _point(pack)["cands"] = [
        ["H003", 300, 3500],
        ["H002", 480, 6000],
        ["H001", 1320, 18400],
        ["H004", 1800, 26000],
    ]
    exceptions = [_active_exception(hid) for hid in ("H003", "H002", "H001", "H004")]
    result = _run(pack, colour="yellow", exceptions=exceptions)
    assert result == {
        "plan": [],
        "alternatives": [],
        "reason": "NONE",
        "stabilise_option": None,
        "skipped": [
            {"hospital_id": hid, "capability": "emergency", "until_ts": "2026-12-17T00:00:00Z"}
            for hid in ("H003", "H002", "H001", "H004")
        ],
    }


def test_identical_times_prefers_government_before_private(pack):
    _point(pack)["cands"] = [
        ["H002", 300, 6000],
        ["H003", 300, 3500],
        ["H001", 300, 18400],
        ["H004", 300, 26000],
    ]
    # Order: gov L1 (H001), gov L2 (H004), gov L3 (H002), private L2 (H003).
    result = _run(pack, colour="yellow")
    assert [leg["hospital_id"] for leg in result["plan"]] == ["H004"]
    assert result["alternatives"] == ["H001", "H002"]
    assert result["reason"] == "PREFERRED"


def test_identical_times_and_ownership_sort_by_level(pack):
    _point(pack)["cands"] = [
        ["H002", 300, 6000],
        ["H004", 300, 26000],
    ]
    result = _run(pack, colour="yellow")
    assert [leg["hospital_id"] for leg in result["plan"]] == ["H004"]
    assert result["alternatives"] == ["H002"]


def test_complete_tie_orders_by_hospital_id(pack):
    pack["hospitals"]["H000"] = copy.deepcopy(pack["hospitals"]["H001"])
    _point(pack)["cands"] = [
        ["H001", 300, 7000],
        ["H000", 300, 7000],
    ]
    result = _run(pack, colour="red")
    assert result["plan"] == [
        {"hospital_id": "H000", "seconds": 300, "metres": 7000, "from": None}
    ]
    assert result["alternatives"] == ["H001"]
    assert result["reason"] == "L1_NEAREST"


def test_nearest_level1_is_chosen_without_distance_cutoff(pack):
    _point(pack)["cands"] = [["H001", 2400, 90000]]
    result = _run(pack, colour="red")
    assert result["reason"] == "L1_NEAREST"
    assert result["plan"] == [
        {"hospital_id": "H001", "seconds": 2400, "metres": 90000, "from": None}
    ]


def test_stabilise_hospital_is_an_option_not_the_plan(pack):
    _point(pack)["cands"] = [["H001", 1320, 20001], ["H002", 480, 6000]]
    result = _run(pack, colour="red")
    assert result["reason"] == "L1_NEAREST"
    assert [leg["hospital_id"] for leg in result["plan"]] == ["H001"]
    option = result["stabilise_option"]
    assert option["hospital_id"] == "H002"
    assert option["status"] == "requires_protocol"
    assert option["transfer"]["hospital_id"] == "H001"
    assert option["transfer"]["metres"] == 24000
    assert option["transfer"]["from"] == "H002"


def test_removed_distance_key_is_not_read(pack):
    # The former red_l1_max_km threshold no longer exists in rules; the result
    # must not depend on it.
    pack["rules"]["thresholds"].pop("red_l1_max_km", None)
    result = _run(pack, colour="red")
    assert result["reason"] == "L1_NEAREST"
    assert result["plan"] == [
        {"hospital_id": "H001", "seconds": 1320, "metres": 18400, "from": None},
    ]
    assert result["stabilise_option"]["hospital_id"] == "H003"
    assert result["alternatives"] == ["H003", "H002"]


def test_configurable_destination_preferences_are_read_from_rules(pack):
    destination = pack["rules"]["destination"]["yellow"]
    destination["prefer"] = {"ownership": "private", "levels": [2]}
    result = _run(pack, colour="yellow")
    assert [leg["hospital_id"] for leg in result["plan"]] == ["H003"]
    assert result["alternatives"] == ["H002", "H001"]
    assert result["reason"] == "PREFERRED"

    green = pack["rules"]["destination"]["green"]
    green["prefer"] = {"ownership": "private", "levels": [3]}
    result = _run(pack, colour="green")
    # Preferred group absent -> fall back to any private hospital, then any.
    assert [leg["hospital_id"] for leg in result["plan"]] == ["H003"]
    assert result["reason"] == "PREFERRED"

    pack["rules"]["destination"]["red"]["stabilise_levels"] = [3]
    result = _run(pack, colour="red")
    assert result["reason"] == "L1_NEAREST"
    assert [leg["hospital_id"] for leg in result["plan"]] == ["H001"]
    assert result["stabilise_option"]["hospital_id"] == "H002"


def test_missing_hospital_reference_rejected(pack):
    _point(pack)["cands"] = [["H999", 100, 1000]]
    with pytest.raises(SelectionInputError, match="missing hospital"):
        _run(pack)

    # Even a candidate excluded by an exception must reference a valid hospital.
    _point(pack)["cands"] = [["H999", 100, 1000]]
    exceptions = [_active_exception("H999", capability="emergency")]
    with pytest.raises(SelectionInputError, match="missing hospital"):
        _run(pack, exceptions=exceptions)


def test_duplicate_hospital_candidate_rejected(pack):
    _point(pack)["cands"] = [
        ["H001", 1320, 18400],
        ["H001", 1500, 19000],
    ]
    with pytest.raises(SelectionInputError, match="duplicate candidate"):
        _run(pack)


@pytest.mark.parametrize(
    "bad_seconds", [-1, -0.01, math.inf, -math.inf, math.nan, "100", None, True]
)
def test_negative_or_non_finite_travel_duration_rejected(pack, bad_seconds):
    _point(pack)["cands"] = [["H001", bad_seconds, 18400]]
    with pytest.raises(SelectionInputError):
        _run(pack)


@pytest.mark.parametrize("bad_metres", [-1, math.inf, -math.inf, math.nan, "100", None, True])
def test_invalid_candidate_distance_rejected(pack, bad_metres):
    _point(pack)["cands"] = [["H001", 1320, bad_metres]]
    with pytest.raises(SelectionInputError):
        _run(pack)


def test_malformed_candidate_tuple_rejected(pack):
    _point(pack)["cands"] = [["H001", 1320]]
    with pytest.raises(SelectionInputError):
        _run(pack)


def test_missing_h2h_entry_rejected(pack):
    del pack["h2h"]["H002"]["H001"]
    with pytest.raises(SelectionInputError, match="missing h2h route"):
        _run(pack, point_id="P0800F")


MISSING = object()


@pytest.mark.parametrize(
    "route",
    [
        MISSING,
        None,
        "bad",
        [1500],
        [1500, 24000, 1],
        [-1, 24000],
        [math.inf, 24000],
        [math.nan, 24000],
        [1500, -5],
        [1500, math.nan],
    ],
    ids=["missing", "null", "string", "one-item", "three-items", "negative-sec", "inf-sec", "nan-sec", "negative-m", "nan-m"],
)
def test_invalid_or_unreachable_second_leg_rejected(pack, route):
    if route is MISSING:
        del pack["h2h"]["H002"]["H001"]
    else:
        pack["h2h"]["H002"]["H001"] = route
    with pytest.raises(SelectionInputError):
        _run(pack, point_id="P0800F")


@pytest.mark.parametrize("bad_multiplier", [-1, 0, math.inf, -math.inf, math.nan, "1.0", None, True])
def test_invalid_speed_multiplier_rejected(pack, bad_multiplier):
    pack["speed"]["day"] = bad_multiplier
    with pytest.raises(SelectionInputError, match="speed"):
        _run(pack)


@pytest.mark.parametrize("period", ["dusk", "DAY", "", None])
def test_invalid_period_rejected(pack, period):
    with pytest.raises(SelectionInputError, match="period"):
        _run(pack, period=period)


@pytest.mark.parametrize("colour", ["blue", "", "Red", None])
def test_invalid_colour_rejected(pack, colour):
    with pytest.raises(SelectionInputError, match="colour"):
        _run(pack, colour=colour)


def test_empty_exception_list_works(pack):
    result = _run(pack, colour="red", exceptions=[])
    assert result["reason"] == "L1_NEAREST"
    assert result["skipped"] == []


@pytest.mark.parametrize(
    ("base_seconds", "expected_seconds"),
    [(1, 1), (3, 2), (5, 3), (9, 5)],
)
def test_first_leg_rounds_half_away(pack, base_seconds, expected_seconds):
    # 0.5->1, 1.5->2, 2.5->3, 4.5->5 (banker's rounding would give 0, 2, 2, 4).
    pack["speed"]["day"] = 0.5
    _point(pack)["cands"] = [["H001", base_seconds, 1000]]
    result = _run(pack, colour="red")
    assert result["plan"][0]["seconds"] == expected_seconds


@pytest.mark.parametrize(("route_seconds", "expected_seconds"), [(5, 3), (9, 5)])
def test_second_leg_rounds_half_away(pack, route_seconds, expected_seconds):
    pack["speed"]["day"] = 0.5
    _point(pack, "P0800F")["cands"] = [
        ["H002", 5, 7000],
        ["H004", 9, 11000],
        ["H001", 2700, 41000],
    ]
    pack["h2h"]["H002"]["H001"] = [route_seconds, 24000]
    result = _run(pack, colour="red", point_id="P0800F")
    assert result["reason"] == "L1_NEAREST"
    assert result["plan"] == [
        {"hospital_id": "H001", "seconds": 1350, "metres": 41000, "from": None},
    ]
    assert result["stabilise_option"]["seconds"] == 3
    assert result["stabilise_option"]["transfer"] == {
        "hospital_id": "H001",
        "seconds": expected_seconds,
        "metres": 24000,
        "from": "H002",
    }


def test_fractional_adjusted_duration_rounds_to_integer(pack):
    pack["speed"]["day"] = 1.25
    _point(pack)["cands"] = [["H001", 10, 1000]]
    result = _run(pack, colour="red")
    assert result["plan"][0]["seconds"] == 13  # 10 * 1.25 = 12.5 -> 13


def test_different_order_of_equivalent_input_records(pack):
    expected = _run(pack, colour="red")
    _point(pack)["cands"].reverse()
    assert _run(pack, colour="red") == expected

    exceptions = [_active_exception("H002", capability="ct")]
    expected = _run(pack, colour="red", point_id="P0800F", exceptions=exceptions)
    _point(pack, "P0800F")["cands"].reverse()
    assert _run(pack, colour="red", point_id="P0800F", exceptions=exceptions) == expected


def test_input_objects_are_not_mutated(pack):
    pack_before = copy.deepcopy(pack)
    point = _point(pack, "P0800F")
    point_before = copy.deepcopy(point)
    exceptions = [_active_exception("H002", capability="ct")]
    exceptions_before = copy.deepcopy(exceptions)
    result = select("red", point, pack, exceptions, NOW, "day")
    assert result["reason"] == "L1_NEAREST"
    assert pack == pack_before
    assert point == point_before
    assert exceptions == exceptions_before


def test_exception_boundaries_and_timezone_equivalence(pack):
    exception = {
        "id": 7,
        "hospital_id": "H002",
        "capability": "ct",
        "from_ts": "2026-12-16T10:00:00Z",
        "until_ts": "2026-12-16T11:00:00Z",
    }
    active_result = _run(pack, colour="red", exceptions=[exception], now="2026-12-16T10:00:00Z")
    assert active_result["skipped"] == [
        {"hospital_id": "H002", "capability": "ct", "until_ts": "2026-12-16T11:00:00Z"}
    ]

    # Equivalent instant expressed with a UTC offset.
    offset_now = "2026-12-16T15:30:00+05:30"  # 10:00Z exactly at from_ts.
    assert _run(pack, colour="red", exceptions=[exception], now=offset_now)["skipped"] == [
        {"hospital_id": "H002", "capability": "ct", "until_ts": "2026-12-16T11:00:00Z"}
    ]

    # Active interval is from_ts <= now < until_ts; at until_ts it is inactive.
    expired_result = _run(
        pack, colour="red", exceptions=[exception], now="2026-12-16T11:00:00Z"
    )
    assert expired_result["skipped"] == []


def test_irrelevant_capability_exception_does_not_skip(pack):
    # Yellow requires only "emergency"; a "ct" exception must not skip H002.
    exception = _active_exception("H002", capability="ct")
    result = _run(pack, colour="yellow", exceptions=[exception])
    assert result["skipped"] == []
    assert result["reason"] == "PREFERRED"
    assert result["plan"][0]["hospital_id"] == "H002"


@pytest.mark.parametrize(
    "exception",
    [
        {"hospital_id": "H002", "capability": "ct", "from_ts": "bad", "until_ts": "2026-12-17T00:00:00Z"},
        {"hospital_id": "H002", "capability": "ct", "from_ts": "2026-12-17T00:00:00Z", "until_ts": "2026-12-16T00:00:00Z"},
        {"hospital_id": "H002", "capability": "ct", "from_ts": "2026-12-16T00:00:00Z", "until_ts": "2026-12-16T00:00:00Z"},
        {"hospital_id": "H002", "capability": "ct", "from_ts": "2026-12-16T00:00:00Z"},
        {"hospital_id": "", "capability": "ct", "from_ts": "2026-12-16T00:00:00Z", "until_ts": "2026-12-17T00:00:00Z"},
    ],
)
def test_malformed_exception_rejected(pack, exception):
    with pytest.raises(SelectionInputError):
        _run(pack, colour="red", exceptions=[exception])


def test_malformed_now_rejected(pack):
    with pytest.raises(SelectionInputError):
        _run(pack, colour="red", exceptions=[], now="not-a-timestamp")
