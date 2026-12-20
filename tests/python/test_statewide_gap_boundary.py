"""Statewide gap mask: only points inside Tamil Nadu are kept (MOCK RULE, NOT CLINICAL). Owner: M2 (WS6).

Uses the Natural Earth admin-1 Tamil Nadu polygon in data/raw/boundaries/ (public domain, git-ignored). The
real-boundary tests skip with a reason when that file is absent. The hole test uses a temporary polygon.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from pipeline.statewide_gap import TN_BBOX, build_grid, load_boundary_polygons, point_in_rings

REPO_ROOT = Path(__file__).resolve().parents[2]
BOUNDARY = REPO_ROOT / "data/raw/boundaries/tamil_nadu_admin1.geojson"
OUTPUT = REPO_ROOT / "data/out/gaps/statewide/statewide_gaps.geojson"
CHENNAI = (13.08, 80.27)  # lat, lon, inside
MADURAI = (9.93, 78.12)  # inside
KOCHI = (9.93, 76.27)  # Kerala, outside
BENGALURU = (12.97, 77.59)  # Karnataka, outside
PUDUCHERRY_TOWN = (11.93, 79.83)  # Union Territory, outside the state polygon

needs_boundary = pytest.mark.skipif(
    not BOUNDARY.is_file(),
    reason="Tamil Nadu boundary absent (data/raw/boundaries/tamil_nadu_admin1.geojson); see natural_earth/LICENCE.txt",
)


@pytest.fixture(scope="module")
def rings():
    if not BOUNDARY.is_file():
        pytest.skip("Tamil Nadu boundary absent")
    return load_boundary_polygons(BOUNDARY)


@needs_boundary
def test_point_just_outside_the_border_is_excluded(rings):
    # The southernmost vertex of the state is Kanyakumari. Moving 0.01 degree further south is the Indian Ocean.
    lon, lat = min((pt for ring in rings for pt in ring), key=lambda pt: pt[1])
    assert not point_in_rings(lat - 0.01, lon, rings)
    assert not point_in_rings(*KOCHI, rings)
    assert not point_in_rings(*BENGALURU, rings)
    assert not point_in_rings(*PUDUCHERRY_TOWN, rings)


@needs_boundary
def test_point_inside_the_border_is_included(rings):
    assert point_in_rings(*CHENNAI, rings)
    assert point_in_rings(*MADURAI, rings)


@needs_boundary
def test_masked_grid_keeps_only_in_state_cells(rings):
    cells = build_grid(TN_BBOX, 0.1, lambda lat, lon: point_in_rings(lat, lon, rings))
    assert cells, "the masked grid must not be empty"
    assert all(point_in_rings(c["lat"], c["lon"], rings) for c in cells)
    near_chennai = min(cells, key=lambda c: (c["lat"] - CHENNAI[0]) ** 2 + (c["lon"] - CHENNAI[1]) ** 2)
    assert abs(near_chennai["lat"] - CHENNAI[0]) < 0.1 and abs(near_chennai["lon"] - CHENNAI[1]) < 0.1


@needs_boundary
def test_build_output_contains_only_in_state_points(rings):
    if not OUTPUT.is_file():
        pytest.skip("statewide gap output not built (scripts/v2/build_statewide_gap.py)")
    collection = json.loads(OUTPUT.read_text(encoding="utf-8"))
    features = collection.get("features", [])
    assert features, "built output has no features"
    for feature in features:
        lon, lat = feature["geometry"]["coordinates"][:2]
        assert point_in_rings(lat, lon, rings), feature["properties"].get("id", feature["geometry"]["coordinates"])


def test_unmasked_grid_is_the_bounding_box_and_is_larger():
    cells = build_grid(TN_BBOX, 0.1)
    assert len(cells) == 2451


def test_loader_keeps_holes_so_an_enclave_is_excluded(tmp_path):
    """A square with a square hole. The hole is an enclave: a point inside it is outside the state."""
    feature = {
        "type": "Feature",
        "properties": {"name": "synthetic"},
        "geometry": {
            "type": "Polygon",
            "coordinates": [
                [[0.0, 0.0], [0.0, 10.0], [10.0, 10.0], [10.0, 0.0], [0.0, 0.0]],
                [[4.0, 4.0], [4.0, 6.0], [6.0, 6.0], [6.0, 4.0], [4.0, 4.0]],
            ],
        },
    }
    path = tmp_path / "ring_with_hole.geojson"
    path.write_text(json.dumps(feature), encoding="utf-8")
    rings = load_boundary_polygons(path)
    assert len(rings) == 2
    assert point_in_rings(lat=2.0, lon=2.0, rings=rings)  # in the state, outside the hole
    assert not point_in_rings(lat=5.0, lon=5.0, rings=rings)  # inside the enclave
    assert not point_in_rings(lat=11.0, lon=5.0, rings=rings)  # outside the state
