"""Starter reference select() for M2. Mirrors docs/02_ARCHITECTURE.md section 9.3.
Run:  python contracts/vectors/reference_select.py   (checks contracts/vectors/select.json)
"""
import json, pathlib

ROOT = pathlib.Path(__file__).resolve().parents[1]


def select(colour, point, pack, exceptions, now, period="day"):
    cfg = pack["rules"]; H = pack["hospitals"]; mult = pack["speed"][period]
    req = cfg["required_capabilities"][colour]
    ok, skipped = [], []
    for hid, sec, m in point["cands"]:
        hit = next((e for e in exceptions if e["hospital_id"] == hid and e["capability"] in req
                    and e["from_ts"] <= now < e["until_ts"]), None)
        if hit:
            skipped.append({"hospital_id": hid, "capability": hit["capability"], "until_ts": hit["until_ts"]})
            continue
        h = H[hid]
        ok.append({"id": hid, "seconds": round(sec * mult), "metres": m,
                   "level": h["level"], "ownership": h["ownership"]})
    ok.sort(key=lambda c: (c["seconds"], c["ownership"] != "gov", c["level"], c["id"]))

    def first(level=None, ownership=None, max_m=None):
        for c in ok:
            if level and c["level"] not in level: continue
            if ownership and c["ownership"] != ownership: continue
            if max_m is not None and c["metres"] > max_m: continue
            return c

    plan, reason = [], "NONE"
    stabilise = None
    if colour == "red":
        # Nearest Level 1 by road estimate (no distance cut-off), unless a stabilise
        # hospital is reached sooner.
        l1 = first({1}); stab = first({2, 3})
        if l1:
            plan, reason = [l1], "L1_NEAREST"
            if stab and stab["seconds"] < l1["seconds"]:
                s_h2h, m_h2h = pack["h2h"][stab["id"]][l1["id"]]
                stabilise = {"hospital_id": stab["id"], "seconds": stab["seconds"],
                             "metres": stab["metres"], "from": None,
                             "status": "requires_protocol",
                             "transfer": {"hospital_id": l1["id"],
                                          "seconds": round(s_h2h * mult),
                                          "metres": m_h2h, "from": stab["id"]}}
        elif stab:
            plan, reason = [stab], "NO_L1_FOUND"
    else:
        lv = {2, 3} if colour == "yellow" else {1, 2, 3}
        pick = first(lv, "gov") or first(None, "gov") or first()
        if pick: plan, reason = [pick], "PREFERRED"
    alts = [c["id"] for c in ok if c not in plan][:2]
    legs = []
    for i, c in enumerate(plan):
        if i == 0:
            legs.append({"hospital_id": c["id"], "seconds": c["seconds"], "metres": c["metres"], "from": None})
        else:
            s, m = pack["h2h"][plan[0]["id"]][c["id"]]
            legs.append({"hospital_id": c["id"], "seconds": round(s * mult), "metres": m, "from": plan[0]["id"]})
    return {"plan": legs, "alternatives": alts, "reason": reason, "skipped": skipped,
            "stabilise_option": stabilise}


if __name__ == "__main__":
    pack = json.load(open(ROOT / "fixtures/pack.sample.json"))
    cases = json.load(open(ROOT / "vectors/select.json"))["cases"]
    pts = {p["id"]: p for p in pack["points"]}
    bad = 0
    for c in cases:
        i = c["input"]; pk = json.loads(json.dumps(pack))
        for k, v in i.get("override", {}).items():
            a, b = k.split("."); pk[a][b] = v
        got = select(i["colour"], pts[i["point_id"]], pk, i["exceptions"], i["now"], i["period"])
        if got != c["expected"]:
            bad += 1; print("FAIL", c["name"], got)
    print("all vectors pass" if not bad else f"{bad} failed")
