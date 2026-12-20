# 12 OSRM road routing (Southern Zone)

Status: **real OSRM routing is running** on `localhost:5000` (car profile, MLD) from the
prepared data built on 2026-12-17. A fresh rebuild under `data/osrm/` on 2026-12-19 was
**blocked by Docker memory** (OOM-killed during `osrm-extract`). See "Rebuild blocker".

Routing is road-network baseline estimates, not measured ambulance times.

## Map file used

| Field | Value |
| --- | --- |
| Local path (git-ignored) | `data/raw/osm/tamil-nadu.osm.pbf` |
| Copy made for the 2026-12-19 rebuild attempt (git-ignored) | `data/osrm/tamil-nadu.osm.pbf` |
| Source URL | `https://download.geofabrik.de/asia/india/southern-zone-latest.osm.pbf` (Geofabrik, official) |
| Source page | `https://download.geofabrik.de/asia/india/southern-zone.html` |
| Checksum file | `https://download.geofabrik.de/asia/india/southern-zone-latest.osm.pbf.md5` |
| Size | 561,801,717 bytes (535.7 MiB) |
| MD5 (published by Geofabrik, verified locally) | `eca84695608771b0b62e9c29325cc607` |
| SHA-256 (computed locally) | `ea32dbd035d3ac309223977f4ed2f6e660bd97657d13c087ce6375840df62ef8` |
| Dataset snapshot | 2026-12-16 (HTTP Last-Modified `Thu, 17 Dec 2026 00:04:22 GMT`) |
| Downloaded | 2026-12-17T14:49:27Z |
| Format check | Starts with the OSM PBF `OSMHeader` block; MD5 matches the published file |

The file was not re-downloaded on 2026-12-19. The existing copy was found in
`data/raw/osm/` and checked against the published MD5 and the recorded SHA-256.
Provenance is in `data/raw/osm/provenance.json` (git-ignored).

## Commands

Run from the repository root. Docker Desktop must be running.

Download and checksum (used on 2026-12-17):

```bash
curl -fL --retry 3 -o data/raw/osm/tamil-nadu.osm.pbf \
  https://download.geofabrik.de/asia/india/southern-zone-latest.osm.pbf
curl -fsSL -o data/raw/osm/southern-zone-latest.osm.pbf.md5 \
  https://download.geofabrik.de/asia/india/southern-zone-latest.osm.pbf.md5
echo "eca84695608771b0b62e9c29325cc607  data/raw/osm/tamil-nadu.osm.pbf" | md5sum -c -
sha256sum data/raw/osm/tamil-nadu.osm.pbf
```

Preprocessing (car profile, MLD), into `data/osrm/`:

```bash
mkdir -p data/osrm && cp data/raw/osm/tamil-nadu.osm.pbf data/osrm/
export MSYS_NO_PATHCONV=1            # Git Bash on Windows: stop path mangling
D="C:/Users/LOUJAN B/Golden-Hour/data/osrm"
docker run --rm -v "$D:/data" osrm/osrm-backend osrm-extract -p /opt/car.lua /data/tamil-nadu.osm.pbf
docker run --rm -v "$D:/data" osrm/osrm-backend osrm-partition /data/tamil-nadu.osrm
docker run --rm -v "$D:/data" osrm/osrm-backend osrm-customize /data/tamil-nadu.osrm
```

Serving: the running container `golden-hour-osrm-1` (from `docker compose up -d osrm`)
mounts `data/raw/osm` and runs `osrm-routed --algorithm mld /data/tamil-nadu.osrm` on port 5000.

## Rebuild blocker (2026-12-19)

- `docker info`: server 29.10.1 running; `MemTotal` = 7,976,730,624 bytes (about 7.4 GiB), 12 CPUs.
- `osrm-extract` ran for 7m18s (278 s for extraction, then edge-expanded graph generation).
  It exited with **code 137 (SIGKILL, out of memory)**, so `osrm-partition` and `osrm-customize` never ran.
- The partial outputs in `data/osrm/` were deleted. The build log is kept at `data/osrm/extract.log`
  (git-ignored), which is not committed.
- Fix (for the owner): raise the Docker Desktop memory limit to at least 12 GB (the Dec 17 build
  logged peak RAM of about 4.5 GB in customize), then rerun the three commands above. Expect roughly
  15 minutes and about 7.4 GB of disk for the prepared files.

## Route test

The test ran against the running service on `localhost:5000` on 2026-12-19.

Request (longitude, latitude order):

```
http://localhost:5000/route/v1/driving/78.1198,9.9252;77.7567,8.7139?overview=false
```

Madurai (78.1198, 9.9252) to Tirunelveli (77.7567, 8.7139)

| Field | Value |
| --- | --- |
| `code` | `Ok` |
| `distance` | 161839.6 m (about 161.8 km) |
| `duration` | 8400.9 s (about 2 h 20 min) |
| HTTP time (local, 2 runs) | 17 ms and 24 ms |

Previously recorded smoke test (Chennai to Madurai, `provenance.json`): `Ok`, 457140.3 m, 22813.6 s.

Timing for the prepared data: the Dec 17 logs show extract to customize over about 15 minutes
(20:06 to 20:21 local). The 2026-12-19 attempt ran extract for 7m18s before being killed.

## Client engine labels (step 4)

No code change was needed. `web/helper/src/nav/routeClient.ts` already returns `engine: 'osrm'`
with `estimate: false` for a valid OSRM `code: 'Ok'` response, and `engine: 'mock'` with
`estimate: true` for any fallback (no URL, network error, timeout, bad response). The
backend (`pipeline/routing.py`) records the engine per run, and `api/v2/models.py` accepts
only `osrm` or `mock`.

## Git-ignore

`data/osrm/` was added to `.gitignore` for the built routing data. The map (`*.pbf`) and
`data/raw/osm/` were already ignored.

## Statewide gap grid status (WS6, 2026-12-20)

- Coverage: the running OSRM container serves the Geofabrik Southern Zone extract (Tamil Nadu, Kerala, Karnataka, Andhra Pradesh, Telangana, Puducherry). Route and nearest smoke tests succeeded at north (Chennai), south (Tirunelveli area), east (Cuddalore area), west (Erode area) and centre (Tiruchirappalli area) points. No rebuild was needed. The earlier Docker OOM blocker applies only to a fresh rebuild.
- Build: `.venv/Scripts/python.exe -I scripts/v2/build_statewide_gap.py` reads the release DB read-only, builds a 0.1 degree (about 11 km) grid over an approximate Tamil Nadu bounding box, and calls OSRM `/table` in 50 by 50 chunks. Run time was about 8.7 minutes for 2,451 grid points and 743 hospitals.
- Result (local only, `data/out/gaps/statewide/`, git-ignored): 1,531 points evaluated, 920 off network (no road within 1 km), 0 no-route. Median 21.6 min, worst 176.2 min. Hospitals excluded for snapping: 0.
- Limits: there is no authoritative state boundary in the repository, so the grid is a bounding box. The evaluated area (about 186,000 km²) is larger than Tamil Nadu (about 130,000 km²), so bounding-box points in neighbouring states are included. Supply a boundary with `--boundary <geojson>` to mask it. Hospital coordinates in the demo release are not verified (`coordinates_verified = 0` for all 743). The rule is MOCK RULE, NOT CLINICAL (nearest release hospital by road time, no designation filter). OSRM base times only; the day and night multipliers are the placeholder 1.0.
- API: `GET /v2/gaps/statewide` serves the labelled file, or returns the 503 envelope when it is absent or unlabelled.
