# Local OSRM setup (M2-01 / Task 1)

This runbook reproduces the local car-profile OSRM service used by
`pipeline/routing.py` and `docker-compose.yml`. OSRM estimates are road-network
baseline estimates, **not** measured ambulance travel times.

## Dataset and provenance

Geofabrik does not publish a separate Tamil Nadu state extract. The closest
Geofabrik regional extract is **Southern Zone**, which covers Tamil Nadu and
the neighbouring states/union territories (Kerala, Karnataka, Andhra Pradesh,
Telangana and Puducherry). Any hospital or corridor point inside or near Tamil
Nadu, including hospitals beyond the corridor ends, is therefore inside this
extract.

The file is stored under the name `tamil-nadu.osm.pbf` so the existing
`docker-compose.yml` command (`osrm-routed --algorithm mld /data/tamil-nadu.osrm`)
works unchanged.

| Field | Recorded value |
| --- | --- |
| Source URL | `https://download.geofabrik.de/asia/india/southern-zone-latest.osm.pbf` |
| Source page | `https://download.geofabrik.de/asia/india/southern-zone.html` |
| Local path (git-ignored) | `data/raw/osm/tamil-nadu.osm.pbf` |
| Dataset snapshot date | `2026-12-16` (OSM data up to ~17 h before download) |
| HTTP `Last-Modified` | `Thu, 17 Dec 2026 00:04:22 GMT` |
| Downloaded (UTC) | `2026-12-17T14:49:27Z` |
| Size | `561801717` bytes (535.7 MiB) |
| MD5 (from Geofabrik `.md5`) | `eca84695608771b0b62e9c29325cc607` |
| SHA-256 (computed locally) | `ea32dbd035d3ac309223977f4ed2f6e660bd97657d13c087ce6375840df62ef8` |
| MD5 source | `https://download.geofabrik.de/asia/india/southern-zone-latest.osm.pbf.md5` |
| OSRM image | `osrm/osrm-backend:latest` (digest `sha256:af5d4a83fb90086a43b1ae2ca22872e6768766ad5fcbb07a29ff90ec644ee409`) |
| OSRM backend version | `v5.26.0` |
| Profile | `/opt/car.lua` (car) |
| Routing algorithm | `mld` |
| License | OpenStreetMap contributors, ODbL 1.0 |

A machine-readable copy of this provenance is written to
`data/raw/osm/provenance.json` (git-ignored alongside the extract). The raw
`.osm.pbf`, prepared `.osrm*` files and logs must never be committed.

## Prerequisites

- Docker Desktop (or Docker Engine + Compose v2) running, with enough disk
  space for the 536 MB download plus ~7.4 GB of prepared OSRM files (observed:
  33 files, 7380 MB under `data/raw/osm/`; keep at least 10–15 GB free) and
  enough RAM for preprocessing (observed peak during `osrm-extract`: ~7.4 GB;
  use a machine with >= 12 GB RAM, or run the pre-processing on a larger host
  and copy the prepared files).
- Port 5000 free for the OSRM container.
- Python 3.11 only if you want to run the repository smoke checks/tests.

## Reproduce

Run from the repository root.

### Bash / WSL

```bash
mkdir -p data/raw/osm
curl -fL --retry 3 -o data/raw/osm/tamil-nadu.osm.pbf \
  https://download.geofabrik.de/asia/india/southern-zone-latest.osm.pbf
curl -fsSL -o data/raw/osm/southern-zone-latest.osm.pbf.md5 \
  https://download.geofabrik.de/asia/india/southern-zone-latest.osm.pbf.md5
# Verify before preprocessing (expected eca84695608771b0b62e9c29325cc607)
md5sum -c data/raw/osm/southern-zone-latest.osm.pbf.md5 --ignore-missing 2>/dev/null || \
  echo "eca84695608771b0b62e9c29325cc607  data/raw/osm/tamil-nadu.osm.pbf" | md5sum -c -

docker pull osrm/osrm-backend:latest
docker run --rm -v "$PWD/data/raw/osm:/data" osrm/osrm-backend \
  osrm-extract -p /opt/car.lua /data/tamil-nadu.osm.pbf
docker run --rm -v "$PWD/data/raw/osm:/data" osrm/osrm-backend \
  osrm-partition /data/tamil-nadu.osrm
docker run --rm -v "$PWD/data/raw/osm:/data" osrm/osrm-backend \
  osrm-customize /data/tamil-nadu.osrm

docker compose up -d osrm
curl -fsS "http://localhost:5000/route/v1/driving/80.2707,13.0827;78.1198,9.9252?overview=false"
```

### PowerShell

```powershell
New-Item -ItemType Directory -Force data\raw\osm | Out-Null
curl.exe -fL --retry 3 -o data\raw\osm\tamil-nadu.osm.pbf `
  "https://download.geofabrik.de/asia/india/southern-zone-latest.osm.pbf"
curl.exe -fsSL -o data\raw\osm\southern-zone-latest.osm.pbf.md5 `
  "https://download.geofabrik.de/asia/india/southern-zone-latest.osm.pbf.md5"
$md5 = (Get-FileHash data\raw\osm\tamil-nadu.osm.pbf -Algorithm MD5).Hash.ToLower()
if ($md5 -ne "eca84695608771b0b62e9c29325cc607") { throw "PBF checksum mismatch: $md5" }

docker pull osrm/osrm-backend:latest
docker run --rm -v "${PWD}\data\raw\osm:/data" osrm/osrm-backend `
  osrm-extract -p /opt/car.lua /data/tamil-nadu.osm.pbf
docker run --rm -v "${PWD}\data\raw\osm:/data" osrm/osrm-backend `
  osrm-partition /data/tamil-nadu.osrm
docker run --rm -v "${PWD}\data\raw\osm:/data" osrm/osrm-backend `
  osrm-customize /data/tamil-nadu.osrm

docker compose up -d osrm
curl.exe -fsS "http://localhost:5000/route/v1/driving/80.2707,13.0827;78.1198,9.9252?overview=false"
```

Do not repeat the download or preprocessing when the prepared `tamil-nadu.osrm*`
files already exist and match the recorded extract. To refresh, remove the old
prepared files first and repeat from the download/checksum step.

## Confirm the service

OSRM exposes coordinate order **longitude, latitude** (GeoJSON order).

### Route API

```bash
curl -fsS "http://localhost:5000/route/v1/driving/80.2707,13.0827;78.1198,9.9252?overview=false"
```

The response must have `"code":"Ok"` and a route with `duration` (seconds) and
`distance` (metres).

### Table API (duration + distance)

```bash
curl -fsS "http://localhost:5000/table/v1/driving/80.2707,13.0827;78.1198,9.9252;76.9558,11.0168?annotations=duration,distance"
```

The response must have `"code":"Ok"` and both `durations` and `distances`
matrices with finite road times/metres between the three Tamil Nadu cities.

### Repository-level smoke check

With the service running and `.env` copied from `.env.example`:

```bash
python -c "import os, urllib.request; print(urllib.request.urlopen('http://localhost:5000/route/v1/driving/80.2707,13.0827;78.1198,9.9252?overview=false', timeout=10).status)"
pytest tests/python -q
```

`pipeline/routing.py` defaults to `OSRM_URL` or `http://localhost:5000` and
calls the Table API with direction-aware bearings. The automated Python tests
mock the HTTP transport so they remain runnable without OSRM.

## Observed verification

Verified on `2026-12-17` against the local Docker Compose service
(`golden-hour-osrm-1`, `osrm-routed --algorithm mld`, backend `v5.26.0`,
12 threads, listening on `0.0.0.0:5000`). Startup/restart takes ~30–35 s to
load the prepared MLD graph; wait until the container log shows
`Listening on: 0.0.0.0:5000` (requests sent before then get an empty reply).

- **Route API** `GET /route/v1/driving/80.2707,13.0827;78.1198,9.9252?overview=false`
  (Chennai -> Madurai): `code=Ok`, `duration=22813.6` s (380.2 min),
  `distance=457140.3` m.
- **Table API** `GET /table/v1/driving/80.2707,13.0827;78.1198,9.9252;76.9558,11.0168;77.5385,8.0883;79.3129,9.2876?annotations=duration,distance`
  (Chennai, Madurai, Coimbatore, Kanniyakumari, Rameswaram): `code=Ok`, full
  5x5 `durations` and `distances` matrices. Chennai -> Madurai:
  `22813.6` s / `455657` m; Chennai -> Coimbatore: `23877.4` s / `519218.4` m;
  Kanniyakumari -> Rameswaram: `15090` s / `299590.8` m.
- **Boundary / neighbouring-state coverage** table adding Tirupati (Andhra
  Pradesh), Thiruvananthapuram (Kerala) and Puducherry: `code=Ok`, full 5x5
  matrices. Chennai -> Tirupati `6228.8` s; Chennai -> Thiruvananthapuram
  `38754.9` s; Chennai -> Puducherry `8629.3` s.
- **Pipeline integration** (live service, temporary SQLite sample DB):
  `pipeline.routing.run_routing(... osrm_url="http://localhost:5000")`
  completed and stored 8 `travel` rows and 12 `hospital_travel` rows from
  real OSRM responses.
- **Outside-coverage safety**: raw OSRM has no dataset-bounds rejection and
  snapped the out-of-coverage point `(80.0, 0.0)` to a road on the Tamil Nadu
  coast (`77.549471, 8.079182`, ~934 km away) with `code=Ok`. The pipeline
  client rejects it when `max_snap_distance_m` (default 5000 m) is exceeded:
  `OSRM sources[0] snapped 938517 m from input (limit 5000.0 m)`.
- **Restart persistence**: `docker compose restart osrm` came back routable
  after ~34 s using the existing prepared files; no re-download or
  re-preprocessing occurred.
- **Coverage note**: the Southern Zone extract includes all of Tamil Nadu and
  the surrounding southern states. The corridor and curated hospital
  coordinates are not yet populated by M1 (`config/corridor.yaml` is the
  placeholder `corridor-x`; `data/curated/` has no CSVs/GeoJSON yet), so a
  corridor-specific coverage check must be repeated once M1 publishes them;
  any TN/neighbouring-state coordinates fall inside this extract.

## Edge cases and troubleshooting

| Situation | Handling |
| --- | --- |
| Interrupted download | Re-run `curl -fL --retry 3`; curl resumes/overwrites cleanly when re-run with `-o`. Verify MD5 before preprocessing. |
| Corrupted download | MD5 mismatch -> delete `tamil-nadu.osm.pbf` and re-download; never preprocess an unverified file. |
| Insufficient disk/RAM | Needs ~536 MB raw + ~7.4 GB prepared files; `osrm-extract` peaked at ~7.4 GB RAM on this 536 MB extract (partition ~5.2 GB, customize ~4.5 GB). Free space/RAM or preprocess on a larger machine. |
| OSRM preprocessing failure | Delete partial `tamil-nadu.osrm*` outputs and rerun `extract` -> `partition` -> `customize` in that order. Logs are in `data/raw/osm/osrm-*.log`. |
| Docker service unavailable | Start Docker Desktop (Windows) or `sudo systemctl start docker` (Linux) before `docker compose up -d osrm`. The API/CLI surface a clear routing error when OSRM is unreachable. |
| Container just started / empty reply | MLD graph loading takes ~30–35 s after start or restart. Wait for `Listening on: 0.0.0.0:5000` in `docker compose logs osrm` before testing; requests sent earlier get an empty reply. |
| Port 5000 already in use | Stop the conflicting process or remap the host port; update `OSRM_URL`/`.env` to match. |
| Coordinate outside dataset | Raw OSRM may snap far outside Tamil Nadu (observed ~934 km to a coastal road) and still return `Ok`. Always pass/keep a snap-distance limit; `pipeline/routing.py` rejects waypoints beyond `max_snap_distance_m` (default 5000 m) and validates status codes, so it never stores a fabricated route. |
| Hospital near a region boundary | Southern Zone includes Tamil Nadu plus Kerala, Karnataka, Andhra Pradesh, Telangana and Puducherry, so hospitals just outside TN are covered; farther points may fall outside the extract. |
| Unreachable destination | OSRM returns `null` duration/distance for that table cell; `pipeline/routing.py` omits the pair and records it in the run notes instead of inventing a value. |
| One-way road / divided highway | Handled by the car profile and direction-aware start bearings in `pipeline/routing.py`; verify field hand-check points once M1 supplies real coordinates. |
| Missing/outdated roads in OSM | Known limitation of OSM; record dataset snapshot date in run/pack metadata. Never present OSRM estimates as measured ambulance times. |
| Container restart | Prepared files are bind-mounted from `data/raw/osm/`; `docker compose restart osrm` or `docker compose up -d osrm` reuses them without re-download/preprocess. |
| Re-download avoidance | Keep the prepared `tamil-nadu.osrm*` files; only refresh when intentionally updating the dataset. |

## Checklist mapping (Task 1 / M2-01)

- [x] Inspect existing OSRM Docker Compose configuration.
- [x] Download appropriate regional extract containing Tamil Nadu (Geofabrik Southern Zone; no separate TN extract exists).
- [x] Store in `data/raw/osm/` (git-ignored).
- [x] Record source, dataset date and checksums (`provenance.json` + table above).
- [x] Confirm raw road data excluded from Git (`data/raw/osm/`, `*.pbf` in `.gitignore`).
- [x] Record OSRM version used (image digest + `osrm-routed --version` = `v5.26.0`).
- [x] Preprocess with `osrm-extract` (car profile), `osrm-partition`, `osrm-customize`.
- [x] Start existing OSRM service via `docker compose up -d osrm`.
- [x] Confirm service responds locally and test Route + Table APIs (duration and distance) on Tamil Nadu coordinates.
- [x] Confirm dataset coverage spans Tamil Nadu and neighbouring-state hospitals beyond corridor boundaries (region-level check; corridor-specific rerun pending M1 curated coordinates).
- [x] Document reproducible setup (this file).
