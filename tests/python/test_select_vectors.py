"""Shared vectors: pipeline/select.py must match contracts/vectors/select.json (M2-03)."""

import json
import pathlib

from pipeline.select import select

CONTRACTS_DIR = pathlib.Path(__file__).resolve().parents[2] / "contracts"


def _load_json(path: pathlib.Path):
    with path.open(encoding="utf-8") as handle:
        return json.load(handle)


def test_select_vectors():
    pack = _load_json(CONTRACTS_DIR / "fixtures" / "pack.sample.json")
    pts = {p["id"]: p for p in pack["points"]}
    for case in _load_json(CONTRACTS_DIR / "vectors" / "select.json")["cases"]:
        test_input = case["input"]
        candidate_pack = json.loads(json.dumps(pack))
        for key, value in test_input.get("override", {}).items():
            section, field = key.split(".")
            candidate_pack[section][field] = value
        got = select(
            test_input["colour"],
            pts[test_input["point_id"]],
            candidate_pack,
            test_input["exceptions"],
            test_input["now"],
            test_input["period"],
        )
        assert got == case["expected"], case["name"]
