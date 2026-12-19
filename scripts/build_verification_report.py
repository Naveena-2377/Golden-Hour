"""Build the static human verification HTML report for M1 Phase 2.

Covers every final curated draft hospital candidate (120), five demand-point
map checks, ten routing map cross-check slots (preserved NOT_RUN), corridor
before/after calibration summary and anomaly counts. The report is read-only:
confirm/reject/correct controls are intentionally NOT auto-marked and cannot
change the database. Run: python scripts/build_verification_report.py
"""

from __future__ import annotations

import csv
import html
import itertools
import json
import math
from pathlib import Path
from typing import Any

from pyproj import Transformer

ROOT = Path(__file__).resolve().parents[1]
HOSPITALS = ROOT / "data" / "curated" / "hospitals.csv"
DESIGNATIONS = ROOT / "data" / "curated" / "designations.csv"
ACTIVE = ROOT / "data" / "raw" / "derived" / "nk48_active_candidates.csv"
SUMMARY = ROOT / "data" / "raw" / "derived" / "nk48_selection_summary.json"
REACH = ROOT / "data" / "raw" / "derived" / "m1_osrm_reachability_phase2.json"
CALIB = ROOT / "data" / "raw" / "derived" / "m1_corridor_calibration.json"
GEOJSON = ROOT / "data" / "curated" / "corridor.geojson"
ROUTING_CHECK = ROOT / "tests" / "field" / "routing_check.csv"
OUT = ROOT / "docs" / "m1_hospital_verification.html"

API_URL = "https://chtn.cmchistn.com/api/v1/nk48-hospitals/?json=true"
PUBLIC_URLS = {
    "go46_2022": "https://cms.tn.gov.in/cms_migrated/document/GO/hfw_e_46_2022.pdf",
    "fsr_nh4_2011": "https://nhai.gov.in/nhai/Doc/10Mar11/Feasibility%20Report.pdf",
    "eoi_ro_chennai_2018": "https://nhai.gov.in/nhai/sites/default/files/tender/OtherDocuments/2_EOI-HWNMini_Toilet_ROChennai__1_.pdf",
}


def e(value: Any) -> str:
    return html.escape(str(value if value is not None else ""), quote=True)


def maps_links(lat: float, lon: float) -> str:
    g = f"https://www.google.com/maps/search/?api=1&query={lat:.7f},{lon:.7f}"
    o = f"https://www.openstreetmap.org/?mlat={lat:.7f}&mlon={lon:.7f}#map=17/{lat:.7f}/{lon:.7f}"
    return (
        f'<a href="{e(g)}" target="_blank" rel="noopener">Google Maps</a> · '
        f'<a href="{e(o)}" target="_blank" rel="noopener">OpenStreetMap</a>'
    )


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def main() -> int:
    hospitals = read_csv(HOSPITALS)
    designations = read_csv(DESIGNATIONS)
    active = read_csv(ACTIVE)
    summary = json.loads(SUMMARY.read_text(encoding="utf-8"))
    reach = json.loads(REACH.read_text(encoding="utf-8"))
    calib = json.loads(CALIB.read_text(encoding="utf-8"))
    geojson = json.loads(GEOJSON.read_text(encoding="utf-8"))
    coords = geojson["features"][0]["geometry"]["coordinates"]
    manifest = json.loads((ROOT / "data" / "raw" / "manifest.json").read_text(encoding="utf-8"))

    # NK48 raw metadata by assigned hospital id.
    nk48_by_hospital: dict[str, dict[str, str]] = {}
    for row in active:
        hid = row["matched_hospital_id"] or row["proposed_hospital_id"]
        nk48_by_hospital[hid] = row

    des_by_hospital: dict[str, list[dict[str, str]]] = {}
    for row in designations:
        des_by_hospital.setdefault(row["hospital_id"], []).append(row)
    reach_by_id = {item["id"]: item for item in reach["hospitals"]}

    # Raw source document index from manifest.
    docs = list(manifest["documents"])

    # Fractional-km interpolation along calibrated geometry (UTM 44N).
    transformer = Transformer.from_crs("EPSG:4326", "EPSG:32644", always_xy=True)
    inverse = Transformer.from_crs("EPSG:32644", "EPSG:4326", always_xy=True)
    utm_points = [transformer.transform(float(lon), float(lat)) for lon, lat in coords]
    cumulative = [0.0]
    for first, second in itertools.pairwise(utm_points):
        cumulative.append(cumulative[-1] + math.hypot(second[0] - first[0], second[1] - first[1]))

    def point_at_fraction(fraction: float) -> tuple[float, float]:
        target = max(0.0, min(cumulative[-1], fraction * cumulative[-1]))
        lo, hi = 0, len(cumulative) - 1
        while lo + 1 < hi:
            mid = (lo + hi) // 2
            if cumulative[mid] <= target:
                lo = mid
            else:
                hi = mid
        span = cumulative[hi] - cumulative[lo]
        t = 0.0 if span <= 0 else (target - cumulative[lo]) / span
        x = utm_points[lo][0] + t * (utm_points[hi][0] - utm_points[lo][0])
        y = utm_points[lo][1] + t * (utm_points[hi][1] - utm_points[lo][1])
        lon, lat = inverse.transform(x, y)
        return float(lat), float(lon)

    # Five demand-point map checks.
    demand_checks = []
    for km in (15, 35, 55, 80, 105):
        lat, lon = point_at_fraction((km - 13.8) / 93.291)
        demand_checks.append(
            {
                "id": f"P{km * 10:04d}F/P{km * 10:04d}R",
                "km": km,
                "lat": lat,
                "lon": lon,
            }
        )

    # Ten routing cross-check slots (preserve CSV markers/status, add geometry point).
    routing_rows = read_csv(ROUTING_CHECK)
    routing_checks = []
    for row in routing_rows:
        marker = float(row["km_marker"])
        lat, lon = point_at_fraction(marker / 93.291)
        routing_checks.append(
            {
                "check_id": row["check_id"],
                "marker": marker,
                "absolute_km": round(13.8 + marker, 3),
                "status": row["status"],
                "lat": lat,
                "lon": lon,
                "notes": row.get("notes", ""),
            }
        )

    # Build hospital cards.
    cards: list[str] = []
    for hospital in hospitals:
        hid = hospital["id"]
        lat, lon = float(hospital["lat"]), float(hospital["lon"])
        name = hospital["name_en"]
        is_phase1 = hid <= "H015"
        nk48 = nk48_by_hospital.get(hid)
        des_list = des_by_hospital.get(hid, [])
        reach_item = reach_by_id.get(hid, {})
        flags: list[str] = []
        if nk48:
            raw_flags = nk48.get("validation_flags", "")
            if raw_flags:
                flags.extend([part.strip() for part in raw_flags.split(";") if part.strip()])
        des_html = []
        for d in des_list:
            scheme = d["scheme"]
            effective = d["effective_on"] or "blank (not stated in extracted source)"
            des_html.append(
                "<li><strong>" + e(scheme) + " Level " + e(d["level"]) + "</strong>"
                + " — order_ref: " + e(d["order_ref"])
                + "; effective_on: " + e(effective)
                + "<br><span class='small'>source: " + e(d["source"]) + "</span></li>"
            )
        # Campus/entrance.
        if is_phase1:
            campus = (
                f"<strong>Address (Phase 1 draft):</strong> {e(hospital['address'] or 'blank')} "
                "Campus/entrance is a candidate only; confirm the emergency block/entrance on the map and/or call the facility."
            )
        else:
            campus = (
                "NK48 directory lists facility name/district only (no street address, block or entrance). "
                "Campus and emergency entrance are <strong>not verified</strong>; confirm the pin on satellite/Street View and campus layout."
            )
        if hid == "H004":
            campus += (
                " <strong>Omandurar flag:</strong> directory row 220 (Govt Omandhurar Medical College &amp; Hospital) and row 224 "
                "(Govt Super Speciality Hospital, Omandur) are separate rows; campus/block/identity requires human check."
            )
        if hid == "H005":
            campus += " <strong>Conflict:</strong> NK48 directory coordinate (row 221) is ~3.2 km from this Phase 1 OSM candidate; both positions must be checked, do not silently swap."
        if hid == "H009":
            campus += " <strong>Conflict:</strong> NK48 directory coordinate (row 244) is ~1.9 km from this Phase 1 OSM candidate; verify facility identity/entrance."
        if hid == "H012":
            campus += " <strong>Conflict:</strong> NK48 directory coordinate (row 572) is ~758 m from this Phase 1 OSM candidate (near a UPHC/clinic); verify campus and emergency entrance."
        if hid == "H015":
            campus += " <strong>Conflict:</strong> NK48 directory coordinate (row 169) is ~6.9 km from this Phase 1 OSM candidate; verify which point is the hospital."
        if hid == "H006":
            campus += " <strong>Clinical flag:</strong> paediatric facility; age eligibility for the child is a clinical escalation item (not an M1 rule)."
        # Ownership/emergency evidence.
        if is_phase1:
            emergency_evidence = (
                f"<code>is_emergency={e(hospital['is_emergency'])}</code> — Phase 1 draft default; emergency service not independently verified. "
                "Ownership <code>" + e(hospital["ownership"]) + "</code> from supplied orders/registry."
            )
        else:
            emergency_evidence = (
                f"<code>is_emergency={e(hospital['is_emergency'])}</code> — emergency service <strong>not asserted</strong> (0 = not verified; not proof of absence). "
                f"Ownership <code>{e(hospital['ownership'])}</code> from directory directorate <code>{e(nk48['directorate_raw'] if nk48 else '')}</code>. "
                "NK48 scheme membership is not evidence of current emergency capability or availability."
            )
        # Raw directory evidence.
        if nk48:
            dir_evidence = (
                f"NK48 official directory API row <code>{e(nk48['raw_row'])}</code>, s_no <code>{e(nk48['s_no'])}</code>, "
                f"entity_code <code>{e(nk48['entity_code'])}</code>, district <code>{e(nk48['district_raw'])}</code> → <code>{e(nk48['district_norm'])}</code>, "
                f"directorate <code>{e(nk48['directorate_raw'])}</code>, level <code>{e(nk48['level_raw'])}</code>, "
                f"latitude <code>{e(nk48['latitude_raw'])}</code>, longitude <code>{e(nk48['longitude_raw'])}</code>, "
                f"created_on/updated_on <code>{e(nk48['created_on'])}</code> / <code>{e(nk48['updated_on'])}</code>; "
                f"snapshot retrieved 2026-12-19. Source: <a href=\"{e(API_URL)}\" target=\"_blank\" rel=\"noopener\">official NK48 directory API</a>; "
                "raw snapshot <code>data/raw/nk48/nk48_hospitals_api_2026-12-19.json</code>."
            )
            if nk48.get("candidate_note"):
                flags.append("note: " + nk48["candidate_note"])
        else:
            dir_evidence = "Phase 1 draft source only (no NK48 directory row linked)."
        # Reachability.
        if reach_item.get("min_osrm_min") is not None and not reach_item.get("min_osrm_point_id", "").startswith("P"):
            pass
        if reach_item.get("min_osrm_min") is not None:
            reach_html = (
                f"Min local OSRM car proxy: <strong>{e(reach_item['min_osrm_min'])} min</strong> / "
                f"{e(reach_item['min_osrm_distance_m'])} m from nearest checked corridor point "
                f"<code>{e(reach_item.get('min_osrm_point_id'))}</code>; "
                f"within 30-min analysis proxy: <strong>{'YES' if reach_item.get('within_30min_proxy') else 'NO'}</strong>. "
                "Modelled snapshot only; not a clinical rule or field travel time."
            )
        elif reach_item.get("routes"):
            first = reach_item["routes"][0]
            reach_html = f"OSRM route unavailable: {e(first.get('error', 'unknown error'))}"
        else:
            reach_html = "Reachability evidence not available."
        # Expected field-specific flags.
        if is_phase1:
            flags.append("phase1 entity: retained unchanged from Phase 1; coordinates/phone still unverified")
        if nk48 and "shared_coordinate" in nk48.get("validation_flags", ""):
            pass  # shared-coordinate rows are excluded from active candidates
        flags_html = (
            "<ul class='flags'>" + "".join(f"<li>{e(flag)}</li>" for flag in flags) + "</ul>"
            if flags else "<p class='small muted'>No extra directory anomaly flag recorded; all identity/coordinate checks remain pending.</p>"
        )
        # Map options form (read-only static).
        options = f"""
        <div class="decision" data-hospital="{e(hid)}" data-status="PENDING">
          <div class="pending">PENDING — NOT CHECKED (coords_checked=0, phone_verified=0)</div>
          <label><input type="radio" name="decision-{e(hid)}" value="confirm"> Confirm candidate coordinate/campus (only after human map/phone check)</label>
          <label><input type="radio" name="decision-{e(hid)}" value="reject"> Reject candidate</label>
          <label><input type="radio" name="decision-{e(hid)}" value="correct"> Correct coordinate / facility details</label>
          <div class="fields">
            <label>Corrected lat <input type="text" inputmode="decimal" name="lat-{e(hid)}" placeholder="e.g. 13.081234" autocomplete="off"></label>
            <label>Corrected lon <input type="text" inputmode="decimal" name="lon-{e(hid)}" placeholder="e.g. 80.278123" autocomplete="off"></label>
            <label>Reviewer <input type="text" name="reviewer-{e(hid)}" placeholder="Name/role" autocomplete="off"></label>
            <label>Checked at (UTC) <input type="text" name="checked-at-{e(hid)}" placeholder="YYYY-MM-DD or ISO timestamp" autocomplete="off"></label>
            <label class="wide">Evidence / campus / entrance / phone note <textarea name="notes-{e(hid)}" rows="2" placeholder="What did you check, where (map/entrance/phone), and what remains uncertain?"></textarea></label>
          </div>
        </div>"""
        cards.append(
            f"""
    <article class="card" id="hospital-{e(hid)}">
      <h3><span class="hid">{e(hid)}</span> {e(name)}</h3>
      <div class="grid">
        <div>
          <p><strong>Ownership:</strong> <code>{e(hospital['ownership'])}</code> · <strong>Designations:</strong> {e(', '.join(d['scheme'] + ' L' + d['level'] for d in des_list) or 'none')}</p>
          <p class="mono"><strong>Candidate coordinates:</strong> {lat:.7f}, {lon:.7f} &nbsp; {maps_links(lat, lon)}</p>
          <p><strong>Campus / entrance:</strong> {campus}</p>
          <p><strong>Ownership / emergency-service evidence:</strong> {emergency_evidence}</p>
          <p><strong>Raw directory evidence:</strong> {dir_evidence}</p>
          <p><strong>Phase 1 hospital source / provenance:</strong> <span class="small">{e(hospital['source'])}</span> (source_date <code>{e(hospital['source_date'])}</code>)</p>
          <p><strong>Reachability evidence (local OSRM snapshot):</strong> {reach_html}</p>
          <p><strong>Known uncertainty / flags:</strong></p>{flags_html}
        </div>
        <div>
          <p><strong>Designation / scheme evidence (levels kept separate):</strong></p>
          <ul class="designations">{''.join(des_html)}</ul>
        </div>
      </div>
      {options}
    </article>"""
        )

    # Document reference table.
    doc_rows = []
    for document in docs:
        link = f'<a href="../{e(document["raw_path"])}">raw copy</a>'
        url = document.get("source_url")
        if url:
            link += f' · <a href="{e(url)}" target="_blank" rel="noopener">public URL</a>'
        elif document.get("key") in PUBLIC_URLS:
            link += f' · <a href="{e(PUBLIC_URLS[document["key"]])}" target="_blank" rel="noopener">public URL</a>'
        doc_rows.append(
            f"<tr><td>{e(document.get('source_id'))}</td><td>{e(document.get('key'))}</td><td>{e(document.get('title'))}</td>"
            f"<td>{e(document.get('reference'))}</td><td>{e(document.get('document_date'))}</td>"
            f"<td>{e(document.get('pages'))}</td><td>{e(document.get('retrieved_on'))}</td><td>{link}</td></tr>"
        )

    cal = calib
    old = cal["before_phase1_provisional"]
    new = cal["after_calibrated_raw_osrm"]
    stored = cal["phase1_stored_properties_summary"]
    anchor_rows = []
    for key in ("nhai_pim_wayside_site", "nemili_toll_plaza", "walajapet_toll_plaza", "fsr_walajapet_nh46_junction", "endpoint_rfp_end"):
        o = old["anchor_residuals_m"][key]
        n = new["anchor_residuals_m"][key]
        anchor_rows.append(
            f"<tr><td>{e(n['name'])}</td><td>{e(n['reference'])}</td>"
            f"<td>{e(o['along_geometry_m'])} m / {e(o['residual_m'])} m</td>"
            f"<td>{e(n['along_geometry_m'])} m / {e(n['residual_m'])} m</td>"
            f"<td>{e(n['off_geometry_m'])} m</td></tr>"
        )

    held = summary["hold_or_excluded_target_district_valid_rows"]
    held_rows = "".join(
        f"<tr><td>{e(item['raw_row'])}</td><td>{e(item['hospital_name_raw'])}</td><td>{e(item['district_norm'])}</td>"
        f"<td>{e(item['latitude_raw'])}, {e(item['longitude_raw'])}</td><td>{e(item['level'])}</td>"
        f"<td>{e(item['exclusion_reasons'])}</td><td>{e(item['validation_flags'])}</td></tr>"
        for item in held
    )
    invalid = summary["invalid_coordinate_rows"]
    invalid_rows = "".join(
        f"<tr><td>{e(item['raw_row'])}</td><td>{e(item['hospital_name_raw'])}</td><td>{e(item['district_raw'])}</td>"
        f"<td>{e(item['latitude_raw'])}</td><td>{e(item['longitude_raw'])}</td><td>{e(item['coord_parse_note'])}</td></tr>"
        for item in invalid
    )

    demand_rows = "".join(
        f"<tr><td>{e(item['id'])}</td><td>{e(item['km'])}</td><td class='mono'>{item['lat']:.7f}, {item['lon']:.7f}</td>"
        f"<td>{maps_links(item['lat'], item['lon'])}</td><td>PENDING — confirm the point sits on the NH-48 mainline and that the interpolated km is plausible.</td></tr>"
        for item in demand_checks
    )
    routing_html = "".join(
        f"<tr><td>{e(item['check_id'])}</td><td>{e(item['marker'])}</td><td>{e(item['absolute_km'])}</td>"
        f"<td class='mono'>{item['lat']:.7f}, {item['lon']:.7f}</td><td>{maps_links(item['lat'], item['lon'])}</td>"
        f"<td><strong>{e(item['status'])}</strong></td><td>PENDING — compare map point with route/map; record osrm_seconds, map_seconds, deviation and status in tests/field/routing_check.csv.</td></tr>"
        for item in routing_checks
    )

    html_text = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>M1 Phase 2 — Human verification report (DEMO / DRAFT, PENDING)</title>
<style>
  :root {{ --ink:#1d232a; --muted:#5b6773; --line:#d5dbe1; --warn:#8a3b00; --bg:#f6f8fa; --card:#ffffff; --pending:#a12a00; }}
  * {{ box-sizing: border-box; }}
  body {{ margin:0; font-family: system-ui, -apple-system, "Segoe UI", Roboto, Arial, sans-serif; color:var(--ink); background:var(--bg); line-height:1.45; }}
  header {{ background:#16222e; color:#fff; padding:26px 28px; }}
  header h1 {{ margin:0 0 8px; font-size:1.55rem; }}
  header p {{ margin:4px 0; max-width:1100px; }}
  .banner {{ background:#fff3cd; border-left:6px solid #c77700; padding:12px 16px; margin:16px 0; }}
  main {{ max-width:1280px; margin:0 auto; padding:18px 22px 60px; }}
  section {{ background:var(--card); border:1px solid var(--line); border-radius:8px; padding:16px 18px; margin:16px 0; }}
  h2 {{ margin-top:0; font-size:1.25rem; border-bottom:1px solid var(--line); padding-bottom:6px; }}
  h3 {{ margin:0 0 10px; font-size:1.06rem; }}
  .hid {{ display:inline-block; background:#16222e; color:#fff; border-radius:4px; padding:1px 7px; font-family: ui-monospace, Consolas, monospace; }}
  .card {{ border:1px solid var(--line); border-left:5px solid var(--pending); border-radius:6px; padding:14px 16px; margin:14px 0; background:#fff; }}
  .grid {{ display:grid; grid-template-columns: 1.25fr 1fr; gap:18px; }}
  @media (max-width: 900px) {{ .grid {{ grid-template-columns: 1fr; }} }}
  .mono, code {{ font-family: ui-monospace, Consolas, monospace; font-size:0.88em; }}
  .small {{ font-size:0.84rem; color:var(--muted); }}
  .muted {{ color:var(--muted); }}
  ul.flags {{ margin:4px 0 8px 18px; padding:0; color:#7a2c00; }}
  ul.designations {{ margin:4px 0 0 18px; padding:0; }}
  ul.designations li {{ margin-bottom:8px; }}
  .decision {{ margin-top:10px; padding:10px 12px; border:1px dashed #b8c1ca; background:#fbfcfd; border-radius:6px; }}
  .pending {{ display:inline-block; font-weight:700; color:#fff; background:var(--pending); padding:2px 8px; border-radius:4px; margin-bottom:8px; font-size:0.82rem; letter-spacing:0.02em; }}
  .decision label {{ display:inline-block; margin:3px 16px 3px 0; font-size:0.9rem; }}
  .decision .fields {{ display:flex; flex-wrap:wrap; gap:8px 14px; margin-top:8px; }}
  .decision .fields label {{ display:flex; flex-direction:column; font-size:0.78rem; color:var(--muted); gap:2px; }}
  .decision .fields label.wide {{ flex:1 1 420px; }}
  .decision input[type=text], .decision textarea {{ font:inherit; font-size:0.88rem; padding:4px 6px; border:1px solid #b8c1ca; border-radius:4px; color:var(--ink); background:#fff; }}
  table {{ border-collapse:collapse; width:100%; font-size:0.86rem; }}
  th, td {{ border:1px solid var(--line); padding:6px 8px; text-align:left; vertical-align:top; }}
  th {{ background:#eef2f5; }}
  .scroll {{ overflow-x:auto; }}
  a {{ color:#0b5cad; }}
  .kpi {{ display:flex; flex-wrap:wrap; gap:10px; margin:10px 0; }}
  .kpi div {{ border:1px solid var(--line); border-radius:6px; padding:8px 12px; background:#fbfcfd; min-width:150px; }}
  .kpi strong {{ display:block; font-size:1.15rem; }}
  footer {{ color:var(--muted); font-size:0.82rem; padding:0 22px 30px; max-width:1280px; margin:0 auto; }}
  @media print {{ .decision {{ break-inside: avoid; }} body {{ background:#fff; }} header {{ background:#fff; color:#000; border-bottom:2px solid #000; }} }}
</style>
</head>
<body>
<header>
  <h1>M1 Phase 2 — Human verification report: NH-48 Maduravoyal–Walajapet corridor candidates</h1>
  <p><strong>DEMO / DRAFT — NOT VERIFIED.</strong> Every final candidate has <code>coords_checked=0</code> and <code>phone_verified=0</code>; no decision is pre-filled or auto-marked.</p>
  <p>Generated 2026-12-19 · corridor <code>corridor-x</code> (id retained; calibrated draft geometry, not an official NHAI alignment) · status: PENDING HUMAN REVIEW</p>
</header>
<main>
<div class="banner">
  <strong>How to use this report.</strong> This HTML is a static checklist; radio buttons/text fields do not save or modify any database/CSV and are not evidence by themselves.
  A named person must independently check each candidate on a map (and phone where relevant), then record the decision, evidence, reviewer and timestamp in the human verification log/workflow and only then set
  <code>coords_checked=1</code> (and <code>phone_verified=1</code> only after an actual phone check with the verified number stored). Never infer current emergency capability, phone or availability from NK48/TAEI scheme membership or designation level.
  Confirm/reject/correct-coordinate options are provided per candidate below; all remain <strong>PENDING</strong>.
</div>

<section id="summary">
  <h2>1. Scope and status summary</h2>
  <div class="kpi">
    <div><strong>{len(hospitals)}</strong>final candidate hospitals<br><span class="small">15 Phase 1 TAEI entities + 105 new NK48-only entities</span></div>
    <div><strong>{len(designations)}</strong>designation rows<br><span class="small">15 TAEI + 120 NK48; levels kept separate</span></div>
    <div><strong>{sum(1 for h in hospitals if h['coords_checked']=='1')}</strong>hospitals with coords_checked=1<br><span class="small">all {len(hospitals)} are 0</span></div>
    <div><strong>{sum(1 for h in hospitals if h['phone_verified']=='1')}</strong>hospitals with phone_verified=1<br><span class="small">phone columns blank until verified</span></div>
    <div><strong>{len(held)}</strong>target-district NK48 rows held out<br><span class="small">low precision / far / shared coordinate</span></div>
    <div><strong>{len(invalid)}</strong>raw rows with invalid coordinates<br><span class="small">of {summary['counts']['raw_rows']} directory rows</span></div>
  </div>
  <p class="small">Sources: 3 added official PDFs ({', '.join(document.get('key','') for document in docs[8:])}) copied byte-for-byte and hashed in <code>data/raw/manifest.json</code>;
  NK48 official directory API snapshot (773 rows, retrieved 2026-12-19, API record timestamps 2026-06-25 12:31:23) preserved unchanged at <code>data/raw/nk48/nk48_hospitals_api_2026-12-19.json</code>.
  Derived audit files: <code>data/raw/derived/nk48_hospitals_clean.csv</code>, <code>nk48_excluded_rows.csv</code>, <code>nk48_anomaly_inventory.csv</code>, <code>nk48_active_candidates.csv</code>, <code>nk48_selection_summary.json</code>.
  <strong>source_date meaning:</strong> retrieval date of the primary source evidence for the row (2026-12-18 for Phase 1 coordinates; 2026-12-19 for NK48 directory rows). It is <em>not</em> publication date, effective date or manual verification date; those are tracked separately in the manifest/designations or remain blank/pending.</p>
  <p class="small"><strong>NK48 directory entries</strong> are scheme listings only. Directory rows 227, 222, 223, 220, 221, 225, 704, 198, 244, 247, 246, 572, 417, 168 and 169 were matched to existing Phase 1 entities H001–H015 as separate NK48 designations (no duplicate hospital rows); the other 105 active rows are new H016–H120 candidates. Isolated suspicious rows (18 target-district rows: low precision, far from district cluster, or shared identical coordinates) are held out of the active candidate list and listed in section 5.</p>
</section>

<section id="corridor">
  <h2>2. Corridor geometry before / after (draft calibration; not official alignment)</h2>
  <p>Root cause investigated in <code>data/raw/derived/m1_corridor_calibration.json</code>: the Phase 1 provisional geometry was an OSRM car route between approximate geocoded endpoints with ~3.9 km start approach roads (EVR Periyar Salai/Chennai Bengaluru Highway) and ~4.0 km off-ramp/NH40/local connector at the end.
  The calibrated draft geometry uses an OSRM car route between NH-48 mainline endpoints (local OSRM v5.26.0 MLD, OSM Geofabrik Southern Zone snapshot 2026-12-16). It is regenerated in <code>data/curated/corridor.geojson</code> with the same feature id <code>corridor-x</code>; the Phase 1 geometry is preserved at <code>data/raw/derived/corridor_provisional_phase1.geojson</code>.
  An earlier explored ~70 m synthetic start stub ([80.16115, 13.061286]) was rejected because it has no source support; no piecewise anchor fitting is applied to demand points (linear official-chainage mapping remains documented in <code>pipeline/corridor.py</code>).</p>
  <div class="scroll"><table>
    <tr><th>Metric</th><th>Phase 1 provisional (stored haversine)</th><th>Phase 1 recomputed UTM 44N</th><th>Calibrated raw OSRM (UTM 44N)</th></tr>
    <tr><td>Geometry length</td><td>{e(stored['geometry_length_m'])} m</td><td>{e(old['utm_length_m'])} m</td><td><strong>{e(new['utm_length_m'])} m</strong></td></tr>
    <tr><td>Difference vs official span {e(new['official_span_m'])} m</td><td>{e(stored['length_difference_m'])} m ({e(stored['length_difference_pct'])}%)</td><td>{e(old['length_difference_m'])} m</td><td><strong>{e(new['length_difference_m'])} m ({e(new['length_difference_pct'])}%)</strong></td></tr>
    <tr><td>Points</td><td>1,401</td><td>{e(old['point_count'])}</td><td>{e(new['point_count'])}</td></tr>
    <tr><td>Mean UTM spacing per official km</td><td>—</td><td>{e(old['mean_spacing_per_official_km_m'])} m</td><td>{e(new['mean_spacing_per_official_km_m'])} m</td></tr>
  </table></div>
  <div class="scroll" style="margin-top:10px"><table>
    <tr><th>Independent anchor</th><th>Chainage reference</th><th>Phase 1 provisional: s / residual</th><th>Calibrated: s / residual</th><th>Calibrated off-geometry</th></tr>
    {''.join(anchor_rows)}
  </table></div>
  <p class="small">Residual = along-geometry distance from start minus official relative chainage (from the 13.800 km start). PIM anchor is used only as an independent sanity check; FSR (Feb 2011) and EOI (2018) chainages predate the RFP span (13.800–107.091 km; 93.291 km) and are not reconciled as official. No official chainage marker or NHAI alignment drawing was supplied.</p>
</section>

<section id="demand-checks">
  <h2>3. Five demand-point map checks (PENDING)</h2>
  <p>Demand points are interpolated at integer km in UTM 44N (EPSG:32644) on the calibrated draft geometry with linear official-chainage mapping; F/R pairs share the same location (direction differs). Check each point on the map: it should sit on the NH-48 mainline and its position along the corridor should be plausible for the labelled km. Record the check in the human verification log; do not set anything to checked without a person's review.</p>
  <div class="scroll"><table>
    <tr><th>Point ID</th><th>Official km</th><th>Candidate lat, lon</th><th>Map links</th><th>Check to perform / status</th></tr>
    {demand_rows}
  </table></div>
</section>

<section id="routing-checks">
  <h2>4. Ten routing map cross-check slots (PENDING — NOT_RUN)</h2>
  <p>Preserved from <code>tests/field/routing_check.csv</code>: 10 planned cross-check slots with starter markers (interpreted as km from corridor start 13.800; absolute official km = 13.800 + marker). Each row below shows the corresponding fractional point on the calibrated geometry and map links. <strong>All statuses remain NOT_RUN</strong>; after a human checks a point on a map against the routing output, fill in <code>point_id,direction,lat,lon,osrm_seconds,osrm_metres,map_seconds,deviation_pct,matrix_complete,unreachable_routes,status,checked_by,checked_at,notes</code> in the CSV. Nothing here is auto-marked.</p>
  <div class="scroll"><table>
    <tr><th>Check</th><th>Starter marker (km from start)</th><th>Absolute official km</th><th>Interpolated lat, lon</th><th>Map links</th><th>CSV status</th><th>Instruction / pending</th></tr>
    {routing_html}
  </table></div>
</section>

<section id="anomalies">
  <h2>5. NK48 directory anomalies and held-out rows</h2>
  <p>All {summary['counts']['raw_rows']} raw directory rows are preserved in <code>data/raw/derived/nk48_hospitals_clean.csv</code>; all rows excluded from the active list are in <code>data/raw/derived/nk48_excluded_rows.csv</code>; flagged rows (including district whitespace/case variants, duplicate entity code <code>H_21147</code> rows 453/454, shared coordinates elsewhere, malformed coordinates) are in <code>data/raw/derived/nk48_anomaly_inventory.csv</code>.
  Target-district valid rows held out ({len(held)}):</p>
  <div class="scroll"><table>
    <tr><th>Raw row</th><th>Name</th><th>District</th><th>Raw lat, lon</th><th>Level</th><th>Exclusion reason</th><th>Flags</th></tr>
    {held_rows}
  </table></div>
  <p style="margin-top:12px">Invalid-coordinate raw rows ({len(invalid)} of {summary['counts']['raw_rows']}; each is excluded and audited):</p>
  <div class="scroll"><table>
    <tr><th>Raw row</th><th>Name</th><th>District</th><th>Latitude raw</th><th>Longitude raw</th><th>Parse note</th></tr>
    {invalid_rows}
  </table></div>
  <p class="small">Note: 15 active NK48 rows were matched to Phase 1 entities H001–H015 as separate NK48 designations; coordinate conflicts (H005 ~3.2 km, H009 ~1.9 km, H012 ~758 m, H015 ~6.9 km) and Omandurar/IOG adjacency are flagged on those cards and remain pending human verification. H004 Omandurar has separate TAEI Level 2 and NK48 Level 1 designations; row 224 (Govt Super Speciality Hospital, Omandur) remains a separate candidate H040 with a nearby-facility flag.</p>
</section>

<section id="sources">
  <h2>6. Source documents and provenance (PDFs unchanged; SHA-256 in manifest)</h2>
  <div class="scroll"><table>
    <tr><th>Source ID</th><th>Key</th><th>Title</th><th>Reference / date</th><th>Document date</th><th>Pages</th><th>Retrieved on</th><th>Links</th></tr>
    {''.join(doc_rows)}
  </table></div>
  <p class="small">Derived artifacts and hashes: <code>data/raw/manifest.json</code>; corridor calibration evidence: <code>data/raw/derived/m1_corridor_calibration.json</code>; OSRM reachability evidence: <code>data/raw/derived/m1_osrm_reachability_phase2.json</code> ({reach['summary']['routes_succeeded']}/{reach['summary']['routes_requested']} routes succeeded; proxy only).</p>
</section>

<section id="hospitals">
  <h2>7. Final hospital candidates ({len(hospitals)}) — all PENDING</h2>
  <p class="small">Every card is a draft candidate. <strong>Google Maps</strong> and <strong>OpenStreetMap</strong> links open the candidate coordinate; verify the facility identity, campus, emergency entrance and current designation/availability. Designation levels are listed separately per scheme (TAEI and NK48 are not merged or equated). The confirm/reject/correct controls are visual checklists only and do not save or alter data.</p>
  {''.join(cards)}
</section>
</main>
<footer>
  Generated by <code>scripts/build_verification_report.py</code> from curated draft data and derived evidence. DEMO / prototype only — not for real emergencies. No hospital row is verified (coords_checked=0, phone_verified=0); no clinical text, level or capability claim is approved by this report. This static HTML is not a verification log.
</footer>
</body>
</html>
"""
    OUT.write_text(html_text, encoding="utf-8")
    print(f"wrote {OUT} ({OUT.stat().st_size} bytes) cards={len(hospitals)} demand_checks={len(demand_checks)} routing_checks={len(routing_checks)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
