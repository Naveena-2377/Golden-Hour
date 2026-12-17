"""Cross-language select() parity cases shared with the TypeScript engine (M2-04)."""

from __future__ import annotations

import copy
import json
import pathlib
from typing import Any

import pytest

from pipeline.select import select

ROOT = pathlib.Path(__file__).resolve().parents[2]
PACK_PATH = ROOT / "contracts" / "fixtures" / "pack.sample.json"
PARITY_PATH = ROOT / "tests" / "parity" / "select_parity.json"

PACK = json.loads(PACK_PATH.read_text(encoding="utf-8"))
PARITY = json.loads(PARITY_PATH.read_text(encoding="utf-8"))


def _apply_mutations(pack: dict[str, Any], mutations: list[dict[str, Any]]) -> None:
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


@pytest.mark.parametrize(
    "case", PARITY["cases"], ids=[case["name"] for case in PARITY["cases"]]
)
def test_select_parity_case(case: dict[str, Any]) -> None:
    scenario = copy.deepcopy(PACK)
    _apply_mutations(scenario, case["input"]["mutations"])
    points = {point["id"]: point for point in scenario["points"]}
    result = select(
        case["input"]["colour"],
        points[case["input"]["point_id"]],
        scenario,
        case["input"]["exceptions"],
        case["input"]["now"],
        case["input"]["period"],
    )
    assert result == case["expected"]
