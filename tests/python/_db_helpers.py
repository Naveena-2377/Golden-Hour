"""Isolated SQLite fixture builders for M2 pipeline tests (no shared state)."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[2]
SCHEMA_PATH = ROOT / "db" / "schema.sql"
RULES_PATH = ROOT / "config" / "rules.yaml"

# Straight synthetic corridor from km_min=0 to km_max=100 (lon decreases,
# lat increases) deliberately passing through the sample demand points
# P0420F (80.065, 12.945) and P0800F (80.01, 12.99).
CORRIDOR_START = (80.12575, 12.89525)  # km 0 (lon, lat)
CORRIDOR_END = (79.98100, 13.01355)  # km 100 (lon, lat)


def rules_from_yaml() -> dict[str, Any]:
    return yaml.safe_load(RULES_PATH.read_text(encoding="utf-8"))


def point_id(km: float, direction: str) -> str:
    return f"P{round(km * 10):04d}{direction}"


def coord_at_km(
    km: float,
    km_min: float = 0.0,
    km_max: float = 100.0,
    start: tuple[float, float] = CORRIDOR_START,
    end: tuple[float, float] = CORRIDOR_END,
) -> tuple[float, float]:
    """Return (lat, lon) at a km marker on the synthetic straight corridor."""
    fraction = (km - km_min) / (km_max - km_min)
    lon = start[0] + fraction * (end[0] - start[0])
    lat = start[1] + fraction * (end[1] - start[1])
    return lat, lon


def open_db(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    conn.commit()
    return conn


def add_source(
    conn: sqlite3.Connection,
    *,
    name: str = "Synthetic sample source",
    retrieved_on: str = "2026-12-16",
    source_id: int = 1,
    url: str | None = None,
) -> int:
    conn.execute(
        "INSERT INTO source (id, name, url, retrieved_on) VALUES (?, ?, ?, ?)",
        (source_id, name, url, retrieved_on),
    )
    return source_id


def add_corridor(
    conn: sqlite3.Connection,
    *,
    corridor_id: str = "corridor-x",
    name: str = "SAMPLE CORRIDOR (synthetic)",
    highway: str = "NH-XX",
    km_min: float = 0.0,
    km_max: float = 100.0,
    coords: Sequence[Sequence[float]] | None = None,
) -> None:
    if coords is None:
        coords = [
            [CORRIDOR_START[0], CORRIDOR_START[1]],
            [CORRIDOR_END[0], CORRIDOR_END[1]],
        ]
    geojson = json.dumps(
        {"type": "LineString", "coordinates": [list(pair) for pair in coords]}
    )
    conn.execute(
        "INSERT INTO corridor (id, name, highway, km_min, km_max, "
        "dir_label_f_en, dir_label_f_ta, dir_label_r_en, dir_label_r_ta, geojson) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            corridor_id,
            name,
            highway,
            km_min,
            km_max,
            "Towards Town B",
            "Towards Town B",
            "Towards Town A",
            "Towards Town A",
            geojson,
        ),
    )


def add_demand_point(
    conn: sqlite3.Connection,
    *,
    corridor_id: str = "corridor-x",
    km: float,
    direction: str,
    lat: float | None = None,
    lon: float | None = None,
    black_spot: str | None = None,
    point_id_value: str | None = None,
) -> str:
    if lat is None or lon is None:
        lat_value, lon_value = coord_at_km(km)
        lat = lat_value if lat is None else lat
        lon = lon_value if lon is None else lon
    pid = point_id_value or point_id(km, direction)
    conn.execute(
        "INSERT INTO demand_point (id, corridor_id, km, direction, lat, lon, black_spot) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (pid, corridor_id, km, direction, lat, lon, black_spot),
    )
    return pid


def add_sample_points(conn: sqlite3.Connection) -> list[str]:
    """Insert the two sample fixture demand points with fixture coordinates."""
    ids = []
    ids.append(
        add_demand_point(
            conn,
            km=42.0,
            direction="F",
            lat=12.945,
            lon=80.065,
        )
    )
    ids.append(
        add_demand_point(
            conn,
            km=80.0,
            direction="F",
            lat=12.99,
            lon=80.01,
        )
    )
    return ids


def add_hospital(
    conn: sqlite3.Connection,
    hospital_id: str,
    *,
    name_en: str | None = None,
    name_ta: str | None = None,
    lat: float,
    lon: float,
    level: int | None = 1,
    levels: Sequence[int] | None = None,
    ownership: str = "gov",
    address: str | None = None,
    phone: str | None = None,
    phone_verified: int = 0,
    is_emergency: int = 1,
    coords_checked: int = 1,
    source_id: int | None = 1,
    updated_on: str = "2026-12-16",
) -> str:
    conn.execute(
        "INSERT INTO hospital (id, name_en, name_ta, lat, lon, address, ownership, "
        "phone, phone_verified, is_emergency, coords_checked, source_id, updated_on) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            hospital_id,
            name_en or f"Hospital {hospital_id}",
            name_ta or f"மருத்துவமனை {hospital_id}",
            lat,
            lon,
            address,
            ownership,
            phone,
            int(phone_verified),
            int(is_emergency),
            int(coords_checked),
            source_id,
            updated_on,
        ),
    )
    designation_levels = list(levels) if levels is not None else ([level] if level else [])
    schemes = ["TAEI", "NK48"]
    for index, lvl in enumerate(designation_levels):
        scheme = schemes[index % len(schemes)]
        conn.execute(
            "INSERT INTO designation (hospital_id, scheme, level, effective_on, source_id) "
            "VALUES (?, ?, ?, ?, ?)",
            (hospital_id, scheme, int(lvl), "2020-01-01", source_id),
        )
    return hospital_id


def add_sample_hospitals(conn: sqlite3.Connection) -> list[str]:
    add_hospital(conn, "H001", lat=12.91, lon=80.10, level=1, ownership="gov",
                 phone="+910000000001", phone_verified=1)
    add_hospital(conn, "H002", lat=12.95, lon=80.06, level=3, ownership="gov")
    add_hospital(conn, "H003", lat=12.94, lon=80.07, level=2, ownership="private")
    add_hospital(conn, "H004", lat=12.98, lon=80.02, level=2, ownership="gov",
                 phone="+910000000004", phone_verified=1)
    return ["H001", "H002", "H003", "H004"]


def add_rule_set(
    conn: sqlite3.Connection,
    *,
    version: str = "0.1-demo",
    status: str = "draft",
    approved_by: str | None = None,
    approved_on: str | None = None,
    rules: Mapping[str, Any] | None = None,
) -> None:
    body = dict(rules) if rules is not None else rules_from_yaml()
    body["version"] = version
    conn.execute(
        "INSERT INTO rule_set (version, body, status, approved_by, approved_on) "
        "VALUES (?, ?, ?, ?, ?)",
        (version, json.dumps(body, ensure_ascii=False), status, approved_by, approved_on),
    )


def add_run(
    conn: sqlite3.Connection,
    *,
    run_id: str = "2026-12-16T09-30Z-sample",
    corridor_id: str = "corridor-x",
    started_at: str = "2026-12-16T09:30:00Z",
    osm_date: str = "2026-12-01",
    engine: str = "osrm 5.27.1",
    speed_day: float = 1.0,
    speed_night: float = 1.0,
    stabilise_min: int = 30,
    rules_version: str = "0.1-demo",
    notes: Mapping[str, Any] | str | None = None,
) -> str:
    if notes is None:
        notes_text = json.dumps({"complete": True})
    elif isinstance(notes, str):
        notes_text = notes
    else:
        notes_text = json.dumps(notes)
    conn.execute(
        "INSERT INTO run (id, corridor_id, started_at, osm_date, engine, "
        "speed_day, speed_night, stabilise_min, rules_version, notes) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            run_id,
            corridor_id,
            started_at,
            osm_date,
            engine,
            speed_day,
            speed_night,
            stabilise_min,
            rules_version,
            notes_text,
        ),
    )
    return run_id


def add_travel(
    conn: sqlite3.Connection,
    rows: Iterable[Mapping[str, Any] | Sequence[Any]],
    *,
    run_id: str = "2026-12-16T09-30Z-sample",
) -> None:
    for row in rows:
        if isinstance(row, Mapping):
            conn.execute(
                "INSERT INTO travel (from_id, hospital_id, seconds, metres, run_id) "
                "VALUES (?, ?, ?, ?, ?)",
                (row["from_id"], row["hospital_id"], row["seconds"], row["metres"], run_id),
            )
        else:
            conn.execute(
                "INSERT INTO travel (from_id, hospital_id, seconds, metres, run_id) "
                "VALUES (?, ?, ?, ?, ?)",
                (*row, run_id),
            )


def add_h2h(
    conn: sqlite3.Connection,
    rows: Iterable[Mapping[str, Any] | Sequence[Any]],
    *,
    run_id: str = "2026-12-16T09-30Z-sample",
) -> None:
    for row in rows:
        if isinstance(row, Mapping):
            conn.execute(
                "INSERT INTO hospital_travel "
                "(from_hospital, to_hospital, seconds, metres, run_id) "
                "VALUES (?, ?, ?, ?, ?)",
                (
                    row["from_hospital"],
                    row["to_hospital"],
                    row["seconds"],
                    row["metres"],
                    run_id,
                ),
            )
        else:
            conn.execute(
                "INSERT INTO hospital_travel "
                "(from_hospital, to_hospital, seconds, metres, run_id) "
                "VALUES (?, ?, ?, ?, ?)",
                (*row, run_id),
            )


def add_exception(
    conn: sqlite3.Connection,
    *,
    exception_id: int = 1,
    hospital_id: str,
    capability: str = "emergency",
    from_ts: str = "2026-12-16T00:00:00Z",
    until_ts: str = "2026-12-17T00:00:00Z",
    note: str | None = "test exception",
    reported_by: str = "test",
    reported_at: str = "2026-12-16T00:00:00Z",
) -> int:
    conn.execute(
        "INSERT INTO exception (id, hospital_id, capability, from_ts, until_ts, "
        "note, reported_by, reported_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (exception_id, hospital_id, capability, from_ts, until_ts, note, reported_by, reported_at),
    )
    return exception_id


# Sample travel matrix matching the frozen gaps fixture values.
SAMPLE_TRAVEL = {
    "P0420F": {"H001": (1320, 18400), "H002": (480, 6000), "H003": (300, 3500),
               "H004": (900, 12000)},
    "P0800F": {"H001": (2700, 36000), "H002": (600, 8000), "H003": (900, 12000),
               "H004": (720, 9000)},
}
SAMPLE_H2H = {
    "H002": {"H001": (1500, 24000)},
    "H003": {"H001": (1400, 22000)},
    "H004": {"H001": (1200, 21000)},
}


def network_rows(
    travel: Mapping[str, Mapping[str, tuple[int, int]]] = SAMPLE_TRAVEL,
    h2h: Mapping[str, Mapping[str, tuple[int, int]]] = SAMPLE_H2H,
) -> tuple[list[tuple[str, str, int, int]], list[tuple[str, str, int, int]]]:
    travel_rows = [
        (point_id_value, hospital_id, seconds, metres)
        for point_id_value, hospitals in travel.items()
        for hospital_id, (seconds, metres) in hospitals.items()
    ]
    h2h_rows = [
        (from_id, to_id, seconds, metres)
        for from_id, targets in h2h.items()
        for to_id, (seconds, metres) in targets.items()
    ]
    return travel_rows, h2h_rows


def build_sample_db(
    path: Path,
    *,
    with_points: bool = True,
    with_run: bool = True,
    travel: Mapping[str, Mapping[str, tuple[int, int]]] | None = None,
    h2h: Mapping[str, Mapping[str, tuple[int, int]]] | None = None,
    status: str = "draft",
    speed_day: float = 1.0,
    speed_night: float = 1.0,
    source_name: str = "Synthetic sample source",
    source_retrieved_on: str = "2026-12-16",
) -> sqlite3.Connection:
    """Create a complete isolated sample database; caller closes connection."""
    conn = open_db(path)
    add_source(conn, name=source_name, retrieved_on=source_retrieved_on)
    add_corridor(conn)
    add_rule_set(conn, status=status)
    if with_points:
        add_sample_points(conn)
    add_sample_hospitals(conn)
    if with_run:
        add_run(conn, speed_day=speed_day, speed_night=speed_night)
        travel_map = SAMPLE_TRAVEL if travel is None else travel
        h2h_map = SAMPLE_H2H if h2h is None else h2h
        travel_rows, h2h_rows = network_rows(travel_map, h2h_map)
        add_travel(conn, travel_rows)
        add_h2h(conn, h2h_rows)
    conn.commit()
    return conn
