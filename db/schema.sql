PRAGMA foreign_keys = ON;

-- ---------- provenance ----------
CREATE TABLE source (
  id            INTEGER PRIMARY KEY,
  name          TEXT NOT NULL,
  url           TEXT,
  retrieved_on  DATE NOT NULL
);

-- ---------- hospitals ----------
CREATE TABLE hospital (
  id             TEXT PRIMARY KEY,                       -- 'H001'
  name_en        TEXT NOT NULL,
  name_ta        TEXT,
  lat            REAL NOT NULL CHECK (lat BETWEEN 7 AND 14),
  lon            REAL NOT NULL CHECK (lon BETWEEN 76 AND 81),
  address        TEXT,
  ownership      TEXT NOT NULL CHECK (ownership IN ('gov','private')),
  phone          TEXT,                                   -- only a verified number; NULL otherwise
  phone_verified INTEGER NOT NULL DEFAULT 0 CHECK (phone_verified IN (0,1)),
  is_emergency   INTEGER NOT NULL DEFAULT 1 CHECK (is_emergency IN (0,1)),
  coords_checked INTEGER NOT NULL DEFAULT 0 CHECK (coords_checked IN (0,1)),  -- data gate: person checked it
  source_id      INTEGER REFERENCES source(id),
  updated_on     DATE NOT NULL
);
CREATE INDEX idx_hospital_checked ON hospital(coords_checked);

CREATE TABLE designation (
  hospital_id  TEXT NOT NULL REFERENCES hospital(id) ON DELETE CASCADE,
  scheme       TEXT NOT NULL CHECK (scheme IN ('TAEI','NK48')),
  level        INTEGER NOT NULL CHECK (level IN (1,2,3)),
  order_ref    TEXT,                                     -- e.g. 'G.O. 46 (Feb 2022)'
  effective_on DATE,
  source_id    INTEGER REFERENCES source(id),
  PRIMARY KEY (hospital_id, scheme)
);

CREATE TABLE exception (
  id           INTEGER PRIMARY KEY,
  hospital_id  TEXT NOT NULL REFERENCES hospital(id) ON DELETE CASCADE,
  capability   TEXT NOT NULL CHECK (capability IN ('emergency','surgery','ct','blood')),
  from_ts      TEXT NOT NULL,
  until_ts     TEXT NOT NULL,                            -- expiry is mandatory
  note         TEXT,
  reported_by  TEXT,                                     -- admin username or source description
  reported_at  TEXT NOT NULL,
  CHECK (until_ts > from_ts)
);
CREATE INDEX idx_exception_active ON exception(hospital_id, until_ts);

CREATE TABLE outcome (                                    -- Tier C
  id           INTEGER PRIMARY KEY,
  hospital_id  TEXT NOT NULL REFERENCES hospital(id) ON DELETE CASCADE,
  capability   TEXT,
  accepted     INTEGER NOT NULL CHECK (accepted IN (0,1)),
  reason       TEXT,
  occurred_on  DATE NOT NULL,
  source_id    INTEGER REFERENCES source(id)
);

-- ---------- corridor and demand points ----------
CREATE TABLE corridor (
  id        TEXT PRIMARY KEY,                             -- 'corridor-x'
  name      TEXT NOT NULL,
  highway   TEXT,
  km_min    REAL NOT NULL,
  km_max    REAL NOT NULL,
  dir_label_f_en TEXT, dir_label_f_ta TEXT,
  dir_label_r_en TEXT, dir_label_r_ta TEXT,
  geojson   TEXT NOT NULL
);

CREATE TABLE demand_point (
  id          TEXT PRIMARY KEY,                           -- 'P0420F'
  corridor_id TEXT NOT NULL REFERENCES corridor(id) ON DELETE CASCADE,
  km          REAL NOT NULL,
  direction   TEXT NOT NULL CHECK (direction IN ('F','R')),
  lat         REAL NOT NULL,
  lon         REAL NOT NULL,
  black_spot  TEXT,                                       -- NULL unless official data matched
  UNIQUE (corridor_id, km, direction)
);
CREATE INDEX idx_dp_corridor ON demand_point(corridor_id, direction, km);

-- ---------- routing results ----------
CREATE TABLE run (
  id             TEXT PRIMARY KEY,                        -- e.g. '2026-12-16T09-30Z-a1b2'
  corridor_id    TEXT NOT NULL REFERENCES corridor(id),
  started_at     TEXT NOT NULL,
  osm_date       DATE,
  engine         TEXT NOT NULL,                           -- 'osrm 5.27.1'
  speed_day      REAL NOT NULL,
  speed_night    REAL NOT NULL,
  stabilise_min  INTEGER,                                 -- scenario (30 or 120)
  rules_version  TEXT NOT NULL,
  notes          TEXT
);

CREATE TABLE travel (
  from_id     TEXT NOT NULL REFERENCES demand_point(id) ON DELETE CASCADE,
  hospital_id TEXT NOT NULL REFERENCES hospital(id) ON DELETE CASCADE,
  seconds     INTEGER NOT NULL,                           -- base (day multiplier 1.0)
  metres      INTEGER NOT NULL,
  run_id      TEXT NOT NULL REFERENCES run(id) ON DELETE CASCADE,
  PRIMARY KEY (from_id, hospital_id, run_id)
);

CREATE TABLE hospital_travel (
  from_hospital TEXT NOT NULL REFERENCES hospital(id) ON DELETE CASCADE,
  to_hospital   TEXT NOT NULL REFERENCES hospital(id) ON DELETE CASCADE,
  seconds       INTEGER NOT NULL,
  metres        INTEGER NOT NULL,
  run_id        TEXT NOT NULL REFERENCES run(id) ON DELETE CASCADE,
  PRIMARY KEY (from_hospital, to_hospital, run_id)
);

CREATE TABLE gap_result (
  run_id          TEXT NOT NULL REFERENCES run(id) ON DELETE CASCADE,
  demand_point_id TEXT NOT NULL REFERENCES demand_point(id) ON DELETE CASCADE,
  category        TEXT NOT NULL CHECK (category IN ('red','yellow','green')),
  period          TEXT NOT NULL CHECK (period IN ('day','night')),
  emergency_id    TEXT REFERENCES hospital(id),
  emergency_sec   INTEGER,
  suitable_id     TEXT REFERENCES hospital(id),           -- NULL if none found
  suitable_sec    INTEGER,
  gap_min         REAL,                                   -- NULL if no suitable hospital
  direct_sec      INTEGER,                                -- Red only: point -> L1
  staged_sec_30   INTEGER,                                -- Red only: stabilise 30
  staged_sec_120  INTEGER,                                -- Red only: stabilise 120
  PRIMARY KEY (run_id, demand_point_id, category, period)
);
CREATE INDEX idx_gap_lookup ON gap_result(run_id, category, period);

-- ---------- rules and packs ----------
CREATE TABLE rule_set (
  version      TEXT PRIMARY KEY,                          -- '0.1-demo'
  body         TEXT NOT NULL,                             -- JSON form of rules.yaml
  status       TEXT NOT NULL CHECK (status IN ('draft','approved','retired')) DEFAULT 'draft',
  approved_by  TEXT,
  approved_on  DATE,
  CHECK (status <> 'approved' OR (approved_by IS NOT NULL AND approved_on IS NOT NULL))
);

CREATE TABLE pack_release (
  id            INTEGER PRIMARY KEY,
  corridor_id   TEXT NOT NULL REFERENCES corridor(id),
  version       TEXT NOT NULL,                            -- '2026.12.1'
  sha256        TEXT NOT NULL,
  size_bytes    INTEGER NOT NULL,
  demo          INTEGER NOT NULL CHECK (demo IN (0,1)),
  rules_version TEXT NOT NULL REFERENCES rule_set(version),
  run_id        TEXT REFERENCES run(id),
  built_at      TEXT NOT NULL,
  file_path     TEXT NOT NULL,
  is_current    INTEGER NOT NULL DEFAULT 0 CHECK (is_current IN (0,1)),
  published_at  TEXT,
  UNIQUE (corridor_id, version)
);
CREATE UNIQUE INDEX idx_pack_current ON pack_release(corridor_id) WHERE is_current = 1;

-- ---------- live-layer logs (anonymous) ----------
CREATE TABLE case_event (
  case_id  TEXT NOT NULL,                                 -- random UUID, no link to a person
  seq      INTEGER NOT NULL,
  ts       TEXT NOT NULL,
  type     TEXT NOT NULL,                                 -- see 05_API_CONTRACT event types
  payload  TEXT NOT NULL DEFAULT '{}',                    -- JSON, never lat/lon
  pack_version  TEXT,
  rules_version TEXT,
  PRIMARY KEY (case_id, seq)
);
CREATE INDEX idx_case_ts ON case_event(ts);

CREATE TABLE alert_mock (
  id          INTEGER PRIMARY KEY,
  case_id     TEXT NOT NULL,
  hospital_id TEXT REFERENCES hospital(id),
  colour      TEXT NOT NULL CHECK (colour IN ('red','yellow','green')),
  payload     TEXT NOT NULL,                              -- signs, casualties, eta (no personal data)
  status      TEXT NOT NULL DEFAULT 'MOCK_NOT_SENT' CHECK (status = 'MOCK_NOT_SENT'),
  created_at  TEXT NOT NULL
);

CREATE TABLE transfer_report (                             -- Tier C
  district  TEXT NOT NULL,
  month     TEXT NOT NULL,                                -- 'YYYY-MM'
  transfers INTEGER NOT NULL,
  source_id INTEGER REFERENCES source(id),
  PRIMARY KEY (district, month)
);

-- ---------- admin ----------
CREATE TABLE admin_user (
  id            INTEGER PRIMARY KEY,
  username      TEXT NOT NULL UNIQUE,
  password_hash TEXT NOT NULL,
  role          TEXT NOT NULL CHECK (role IN ('admin','reviewer'))
);

CREATE TABLE audit_log (
  id        INTEGER PRIMARY KEY,
  ts        TEXT NOT NULL,
  username  TEXT NOT NULL,
  action    TEXT NOT NULL,                                -- 'exception.create', 'rules.approve', 'pack.publish' ...
  target    TEXT,
  detail    TEXT
);
