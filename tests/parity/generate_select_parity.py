"""Generate deterministic cross-language select() parity cases (M2-04).

Run from the repository root:
    python tests/parity/generate_select_parity.py

The generated JSON is committed so both the Python and TypeScript test suites
execute the same scenarios and compare complete outputs.
"""

from __future__ import annotations

import copy
import json
import pathlib
from typing import Any

from pipeline.select import select

ROOT = pathlib.Path(__file__).resolve().parents[2]
PACK_PATH = ROOT / "contracts" / "fixtures" / "pack.sample.json"
OUT_PATH = pathlib.Path(__file__).with_name("select_parity.json")
NOW = "2026-12-16T10:00:00Z"


def apply_mutations(pack: dict[str, Any], mutations: list[dict[str, Any]]) -> None:
    for mutation in mutations:
        target: Any = pack
        parts = mutation["path"].split(".")
        for part in parts[:-1]:
            target = target[int(part)] if isinstance(target, list) else target[part]
        last = parts[-1]
        value = copy.deepcopy(mutation["value"])
        if isinstance(target, list):
            target[int(last)] = value
        else:
            target[last] = value


def case(name: str, colour: str, point_id: str, mutations: list[dict[str, Any]], **extra: Any) -> dict:
    return {
        "name": name,
        "input": {
            "colour": colour,
            "point_id": point_id,
            "now": NOW,
            "period": "day",
            "exceptions": [],
            "mutations": mutations,
            **extra,
        },
    }


def main() -> None:
    pack = json.loads(PACK_PATH.read_text(encoding="utf-8"))
    cases: list[dict[str, Any]] = [
        case(
            "first_leg_rounds_half_away",
            "red",
            "P0420F",
            [
                {"path": "speed.day", "value": 0.5},
                {
                    "path": "points.0.cands",
                    "value": [
                        ["H001", 5, 1000],
                        ["H002", 9, 6000],
                        ["H003", 3, 3500],
                        ["H004", 7, 26000],
                    ],
                },
            ],
        ),
        case(
            "second_leg_rounds_half_away",
            "red",
            "P0800F",
            [
                {"path": "speed.day", "value": 0.5},
                {
                    "path": "points.1.cands",
                    "value": [
                        ["H002", 5, 7000],
                        ["H004", 9, 11000],
                        ["H001", 2700, 41000],
                    ],
                },
                {"path": "h2h.H002.H001", "value": [9, 24000]},
            ],
        ),
        case(
            "tie_break_ownership_level_id",
            "yellow",
            "P0420F",
            [
                {
                    "path": "points.0.cands",
                    "value": [
                        ["H002", 300, 6000],
                        ["H003", 300, 3500],
                        ["H001", 300, 18400],
                        ["H004", 300, 26000],
                    ],
                },
            ],
        ),
        case(
            "threshold_exactly_20km",
            "red",
            "P0420F",
            [
                {
                    "path": "points.0.cands",
                    "value": [["H001", 1320, 20000], ["H002", 480, 6000]],
                },
            ],
        ),
        case(
            "threshold_above_20km_stabilises",
            "red",
            "P0420F",
            [
                {
                    "path": "points.0.cands",
                    "value": [["H001", 1320, 20001], ["H002", 480, 6000]],
                },
            ],
        ),
        case(
            "red_nearest_level1_without_distance_cutoff",
            "red",
            "P0420F",
            [
                {
                    "path": "points.0.cands",
                    "value": [["H001", 2400, 90000]],
                },
            ],
        ),
        case(
            "yellow_prefers_private_l2",
            "yellow",
            "P0420F",
            [
                {
                    "path": "rules.destination.yellow.prefer",
                    "value": {"ownership": "private", "levels": [2]},
                },
            ],
        ),
        case(
            "green_falls_back_to_private",
            "green",
            "P0420F",
            [
                {
                    "path": "rules.destination.green.prefer",
                    "value": {"ownership": "private", "levels": [3]},
                },
            ],
        ),
        case(
            "red_stabilise_levels_from_rules",
            "red",
            "P0420F",
            [
                {"path": "rules.destination.red.stabilise_levels", "value": [3]},
            ],
        ),
        case(
            "all_candidates_excluded",
            "yellow",
            "P0420F",
            [],
            exceptions=[
                {
                    "id": index,
                    "hospital_id": hospital_id,
                    "capability": "emergency",
                    "from_ts": "2026-12-16T00:00:00Z",
                    "until_ts": "2026-12-17T00:00:00Z",
                }
                for index, hospital_id in enumerate(("H003", "H002", "H001", "H004"), start=1)
            ],
        ),
        case(
            "exception_timezone_equivalence",
            "red",
            "P0420F",
            [],
            exceptions=[
                {
                    "id": 7,
                    "hospital_id": "H002",
                    "capability": "ct",
                    "from_ts": "2026-12-16T15:30:00+05:30",
                    "until_ts": "2026-12-16T16:30:00+05:30",
                }
            ],
        ),
        case(
            "fractional_adjusted_duration",
            "red",
            "P0420F",
            [
                {"path": "speed.day", "value": 1.25},
                {"path": "points.0.cands", "value": [["H001", 10, 1000]]},
            ],
        ),
        case(
            "empty_candidate_list",
            "green",
            "P0420F",
            [{"path": "points.0.cands", "value": []}],
        ),
        case(
            "single_candidate",
            "yellow",
            "P0420F",
            [{"path": "points.0.cands", "value": [["H002", 480, 6000]]}],
        ),
    ]

    cases.extend(
        [
            case(
                "future_exception_ignored",
                "red",
                "P0420F",
                [],
                exceptions=[
                    {
                        "id": 1,
                        "hospital_id": "H002",
                        "capability": "ct",
                        "from_ts": "2026-12-16T11:00:00Z",
                        "until_ts": "2026-12-16T12:00:00Z",
                    }
                ],
            ),
            case(
                "expired_exception_ignored",
                "red",
                "P0420F",
                [],
                exceptions=[
                    {
                        "id": 1,
                        "hospital_id": "H002",
                        "capability": "ct",
                        "from_ts": "2026-12-15T00:00:00Z",
                        "until_ts": "2026-12-16T00:00:00Z",
                    }
                ],
            ),
            case(
                "multiple_exceptions_for_one_hospital",
                "red",
                "P0420F",
                [],
                exceptions=[
                    {
                        "id": 1,
                        "hospital_id": "H002",
                        "capability": "emergency",
                        "from_ts": "2026-12-16T12:00:00Z",
                        "until_ts": "2026-12-16T13:00:00Z",
                    },
                    {
                        "id": 2,
                        "hospital_id": "H002",
                        "capability": "ct",
                        "from_ts": "2026-12-16T00:00:00Z",
                        "until_ts": "2026-12-17T00:00:00Z",
                    },
                ],
            ),
            case(
                "duplicate_exception_records",
                "red",
                "P0420F",
                [],
                exceptions=[
                    {
                        "id": 1,
                        "hospital_id": "H002",
                        "capability": "ct",
                        "from_ts": "2026-12-16T00:00:00Z",
                        "until_ts": "2026-12-16T11:00:00Z",
                    },
                    {
                        "id": 1,
                        "hospital_id": "H002",
                        "capability": "ct",
                        "from_ts": "2026-12-16T00:00:00Z",
                        "until_ts": "2026-12-16T12:00:00Z",
                    },
                ],
            ),
            case(
                "unknown_hospital_exception_ignored",
                "red",
                "P0420F",
                [],
                exceptions=[
                    {
                        "id": 1,
                        "hospital_id": "H999",
                        "capability": "emergency",
                        "from_ts": "2026-12-16T00:00:00Z",
                        "until_ts": "2026-12-17T00:00:00Z",
                    }
                ],
            ),
            case(
                "irrelevant_capability_exception_ignored",
                "yellow",
                "P0420F",
                [],
                exceptions=[
                    {
                        "id": 1,
                        "hospital_id": "H002",
                        "capability": "ct",
                        "from_ts": "2026-12-16T00:00:00Z",
                        "until_ts": "2026-12-17T00:00:00Z",
                    }
                ],
            ),
            case(
                "cached_outdated_exception_ignored",
                "red",
                "P0420F",
                [],
                exceptions=[
                    {
                        "id": 1,
                        "hospital_id": "H002",
                        "capability": "ct",
                        "from_ts": "2026-12-10T00:00:00Z",
                        "until_ts": "2026-12-11T00:00:00Z",
                    }
                ],
            ),
            case(
                "device_clock_skew_outside_window",
                "red",
                "P0420F",
                [],
                exceptions=[
                    {
                        "id": 1,
                        "hospital_id": "H002",
                        "capability": "ct",
                        "from_ts": "2026-12-16T00:00:00Z",
                        "until_ts": "2026-12-17T00:00:00Z",
                    }
                ],
                now="2030-01-01T00:00:00Z",
            ),
        ]
    )

    # A larger deterministic candidate set: 12 government L2 hospitals.
    large_hospitals = []
    large_cands = []
    for index in range(12):
        hospital_id = f"H{100 + index}"
        hospital = copy.deepcopy(pack["hospitals"]["H004"])
        hospital["level"] = 2
        hospital["ownership"] = "gov"
        large_hospitals.append({"path": f"hospitals.{hospital_id}", "value": hospital})
        large_cands.append([hospital_id, 1000 + index, 1000 + index])
    cases.append(
        case(
            "large_synthetic_candidate_set",
            "yellow",
            "P0420F",
            large_hospitals
            + [{"path": "points.0.cands", "value": large_cands}],
        )
    )

    # Reordered equivalent candidate records must produce the same result.
    reversed_cands = list(reversed(pack["points"][0]["cands"]))
    cases.append(
        case(
            "reordered_equivalent_records",
            "red",
            "P0420F",
            [{"path": "points.0.cands", "value": reversed_cands}],
        )
    )

    for entry in cases:
        scenario_pack = copy.deepcopy(pack)
        apply_mutations(scenario_pack, entry["input"]["mutations"])
        scenario_points = {point["id"]: point for point in scenario_pack["points"]}
        entry["expected"] = select(
            entry["input"]["colour"],
            scenario_points[entry["input"]["point_id"]],
            scenario_pack,
            entry["input"]["exceptions"],
            entry["input"]["now"],
            entry["input"]["period"],
        )

    payload = {
        "description": (
            "Deterministic cross-language select() parity cases. Both Python and "
            "TypeScript tests load this file and compare complete outputs."
        ),
        "cases": cases,
    }
    OUT_PATH.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {len(cases)} cases to {OUT_PATH}")


if __name__ == "__main__":
    main()
