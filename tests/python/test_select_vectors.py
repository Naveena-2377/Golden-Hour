"""Shared vectors: pipeline/select.py must match contracts/vectors/select.json (M2-03)."""
import json, pathlib
from pipeline.select import select

C = pathlib.Path(__file__).resolve().parents[2] / "contracts"


def test_select_vectors():
    pack = json.load(open(C / "fixtures/pack.sample.json"))
    pts = {p["id"]: p for p in pack["points"]}
    for case in json.load(open(C / "vectors/select.json"))["cases"]:
        i = case["input"]; pk = json.loads(json.dumps(pack))
        for k, v in i.get("override", {}).items():
            a, b = k.split("."); pk[a][b] = v
        got = select(i["colour"], pts[i["point_id"]], pk, i["exceptions"], i["now"], i["period"])
        assert got == case["expected"], case["name"]
