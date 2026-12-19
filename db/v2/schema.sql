-- Golden Hour 2.0 release database (data contract section 5). Owner: M2.
--
-- One immutable SQLite file per dataset release. The importer (api/v2/importer.py) creates it in a
-- temporary file and only then activates it. Foreign keys are enforced per connection by
-- api/v2/database.py (PRAGMA foreign_keys = ON). Journal mode is the SQLite default (DELETE), not WAL:
-- readers open short read-only connections and the file is replaced atomically with os.replace.
--
-- Labelled prototype schema. Static release data only: no live availability, stock or staffing.

CREATE TABLE v2_dataset_release (
    dataset_version TEXT PRIMARY KEY CHECK (length(dataset_version) BETWEEN 1 AND 64),
    schema_version TEXT NOT NULL CHECK (schema_version = '2.0.0'),
    generated_at TEXT NOT NULL,
    source_cutoff TEXT,
    state TEXT NOT NULL CHECK (state = 'Tamil Nadu'),
    demo INTEGER NOT NULL CHECK (demo IN (0, 1)),
    synthetic INTEGER NOT NULL CHECK (synthetic IN (0, 1)),
    hospital_count INTEGER NOT NULL CHECK (hospital_count >= 0),
    district_count INTEGER NOT NULL CHECK (district_count BETWEEN 0 AND 38),
    content_sha256 TEXT NOT NULL CHECK (length(content_sha256) = 64),
    manifest_json TEXT NOT NULL,
    activated_at TEXT NOT NULL,
    CHECK (synthetic = 0 OR demo = 1)
);

CREATE TABLE v2_source (
    source_id TEXT PRIMARY KEY,
    source_name TEXT NOT NULL,
    filename TEXT NOT NULL,
    source_url TEXT,
    sha256 TEXT NOT NULL CHECK (length(sha256) = 64 AND sha256 NOT GLOB '*[^0-9a-f]*'),
    source_data_date TEXT,
    source_data_period TEXT,
    retrieved_at TEXT,
    access_terms TEXT,
    source_kind TEXT NOT NULL CHECK (source_kind IN (
        'official_registry', 'scheme_directory', 'government_order', 'hospital_website',
        'blood_centre_directory', 'osm', 'other'))
);

CREATE TABLE v2_evidence (
    evidence_id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL REFERENCES v2_source(source_id),
    source_record_id TEXT,
    source_row_number INTEGER CHECK (source_row_number IS NULL OR source_row_number >= 1),
    source_page_number INTEGER CHECK (source_page_number IS NULL OR source_page_number >= 1),
    source_field TEXT NOT NULL,
    claim TEXT NOT NULL,
    source_data_date TEXT,
    retrieved_at TEXT,
    verified_at TEXT,
    verification TEXT NOT NULL CHECK (verification IN (
        'documented', 'human_verified', 'conflicting', 'unverified')),
    notes TEXT
);
CREATE INDEX idx_v2_evidence_source ON v2_evidence(source_id);

CREATE TABLE v2_capability (
    capability_code TEXT PRIMARY KEY CHECK (length(capability_code) BETWEEN 1 AND 64),
    label TEXT NOT NULL,
    category TEXT NOT NULL CHECK (category IN (
        'emergency', 'specialty', 'equipment', 'infrastructure', 'blood_service', 'support_service')),
    unit TEXT,
    description TEXT NOT NULL
);

CREATE TABLE v2_schedule (
    schedule_id INTEGER PRIMARY KEY,
    owner_kind TEXT NOT NULL CHECK (owner_kind IN (
        'hospital', 'hospital_capability', 'blood_centre', 'blood_centre_capability')),
    owner_key TEXT NOT NULL,
    timezone TEXT NOT NULL CHECK (timezone = 'Asia/Kolkata'),
    always_open INTEGER CHECK (always_open IS NULL OR always_open IN (0, 1)),
    last_verified_at TEXT,
    UNIQUE (owner_kind, owner_key)
);

CREATE TABLE v2_schedule_interval (
    schedule_id INTEGER NOT NULL REFERENCES v2_schedule(schedule_id) ON DELETE CASCADE,
    weekday INTEGER NOT NULL CHECK (weekday BETWEEN 1 AND 7),
    opens_at TEXT NOT NULL CHECK (length(opens_at) = 5 AND opens_at GLOB '[0-2][0-9]:[0-5][0-9]'
        AND CAST(substr(opens_at, 1, 2) AS INTEGER) <= 23),
    closes_at TEXT NOT NULL CHECK (length(closes_at) = 5 AND closes_at GLOB '[0-2][0-9]:[0-5][0-9]'
        AND CAST(substr(closes_at, 1, 2) AS INTEGER) <= 23),
    end_day_offset INTEGER NOT NULL CHECK (end_day_offset IN (0, 1)),
    PRIMARY KEY (schedule_id, weekday, opens_at, closes_at, end_day_offset)
);

CREATE TABLE v2_hospital (
    hospital_id TEXT PRIMARY KEY CHECK (length(hospital_id) BETWEEN 1 AND 128),
    name_en TEXT NOT NULL CHECK (length(name_en) >= 1),
    name_ta TEXT,
    state TEXT NOT NULL CHECK (state = 'Tamil Nadu'),
    district TEXT,
    district_code TEXT,
    taluk TEXT,
    city TEXT,
    locality TEXT,
    address TEXT,
    pincode TEXT CHECK (pincode IS NULL OR (length(pincode) = 6
        AND pincode GLOB '[1-9][0-9][0-9][0-9][0-9][0-9]')),
    lat REAL CHECK (lat IS NULL OR lat BETWEEN -90 AND 90),
    lon REAL CHECK (lon IS NULL OR lon BETWEEN -180 AND 180),
    entrance_lat REAL CHECK (entrance_lat IS NULL OR entrance_lat BETWEEN -90 AND 90),
    entrance_lon REAL CHECK (entrance_lon IS NULL OR entrance_lon BETWEEN -180 AND 180),
    coordinate_source TEXT,
    coordinates_verified INTEGER NOT NULL CHECK (coordinates_verified IN (0, 1)),
    entrance_coordinates_verified INTEGER NOT NULL CHECK (entrance_coordinates_verified IN (0, 1)),
    coordinate_accuracy_m REAL CHECK (coordinate_accuracy_m IS NULL OR coordinate_accuracy_m >= 0),
    ownership TEXT NOT NULL CHECK (ownership IN ('gov', 'private', 'other', 'unknown')),
    facility_type TEXT NOT NULL CHECK (facility_type IN (
        'hospital', 'medical_college_hospital', 'district_hospital', 'sub_district_hospital',
        'phc', 'uphc', 'chc', 'nursing_home', 'maternity_home', 'specialty_hospital', 'clinic',
        'diagnostic_centre', 'laboratory', 'other', 'unknown')),
    facility_type_raw TEXT,
    speciality_type TEXT NOT NULL CHECK (speciality_type IN ('single', 'multi', 'other', 'unknown')),
    system_of_medicine TEXT NOT NULL CHECK (system_of_medicine IN (
        'allopathic', 'ayush', 'mixed', 'other', 'unknown')),
    system_of_medicine_raw TEXT,
    registration_status TEXT NOT NULL CHECK (registration_status IN (
        'verified', 'pending', 'rejected', 'unknown', 'conflicting')),
    registration_applied_date TEXT,
    operational_status TEXT NOT NULL CHECK (operational_status IN (
        'active', 'closed', 'unknown', 'conflicting')),
    emergency_phone TEXT,
    phone_verified INTEGER NOT NULL CHECK (phone_verified IN (0, 1)),
    total_beds INTEGER CHECK (total_beds IS NULL OR total_beds >= 0),
    icu_beds_total INTEGER CHECK (icu_beds_total IS NULL OR icu_beds_total >= 0),
    nicu_beds_total INTEGER CHECK (nicu_beds_total IS NULL OR nicu_beds_total >= 0),
    picu_beds_total INTEGER CHECK (picu_beds_total IS NULL OR picu_beds_total >= 0),
    operation_theatre_count INTEGER CHECK (operation_theatre_count IS NULL OR operation_theatre_count >= 0),
    schedule_id INTEGER REFERENCES v2_schedule(schedule_id),
    identity_match_status TEXT NOT NULL CHECK (identity_match_status IN ('resolved', 'review_required')),
    conflicting_fields TEXT NOT NULL DEFAULT '[]',
    missing_fields TEXT NOT NULL DEFAULT '[]',
    last_verified_at TEXT,
    synthetic INTEGER NOT NULL CHECK (synthetic IN (0, 1)),
    CHECK ((lat IS NULL) = (lon IS NULL)),
    CHECK ((entrance_lat IS NULL) = (entrance_lon IS NULL)),
    CHECK (phone_verified = 0 OR emergency_phone IS NOT NULL)
);
CREATE INDEX idx_v2_hospital_district ON v2_hospital(district);
CREATE INDEX idx_v2_hospital_facility_type ON v2_hospital(facility_type);

CREATE TABLE v2_hospital_alias (
    hospital_id TEXT NOT NULL REFERENCES v2_hospital(hospital_id),
    alias TEXT NOT NULL CHECK (length(alias) >= 1),
    PRIMARY KEY (hospital_id, alias)
);

CREATE TABLE v2_external_id (
    hospital_id TEXT NOT NULL REFERENCES v2_hospital(hospital_id),
    namespace TEXT NOT NULL CHECK (length(namespace) >= 1),
    value TEXT NOT NULL CHECK (length(value) >= 1),
    PRIMARY KEY (hospital_id, namespace, value)
);
CREATE INDEX idx_v2_external_id_value ON v2_external_id(namespace, value);

CREATE TABLE v2_blood_centre (
    blood_centre_id TEXT PRIMARY KEY CHECK (length(blood_centre_id) BETWEEN 1 AND 128),
    name_en TEXT NOT NULL CHECK (length(name_en) >= 1),
    name_ta TEXT,
    centre_type TEXT NOT NULL CHECK (centre_type IN (
        'blood_bank', 'blood_storage_centre', 'other', 'unknown')),
    associated_hospital_id TEXT REFERENCES v2_hospital(hospital_id),
    district TEXT,
    address TEXT,
    lat REAL CHECK (lat IS NULL OR lat BETWEEN -90 AND 90),
    lon REAL CHECK (lon IS NULL OR lon BETWEEN -180 AND 180),
    coordinates_verified INTEGER NOT NULL CHECK (coordinates_verified IN (0, 1)),
    schedule_id INTEGER REFERENCES v2_schedule(schedule_id),
    license_status TEXT NOT NULL CHECK (license_status IN (
        'documented_valid', 'documented_expired', 'unknown', 'conflicting')),
    license_number TEXT,
    license_expiry TEXT,
    last_verified_at TEXT,
    synthetic INTEGER NOT NULL CHECK (synthetic IN (0, 1)),
    CHECK ((lat IS NULL) = (lon IS NULL))
);

CREATE TABLE v2_contact (
    contact_id TEXT PRIMARY KEY,
    hospital_id TEXT REFERENCES v2_hospital(hospital_id),
    blood_centre_id TEXT REFERENCES v2_blood_centre(blood_centre_id),
    kind TEXT NOT NULL CHECK (kind IN (
        'hospital_general', 'emergency_department', 'ambulance', 'blood_bank', 'reception',
        'other_institutional')),
    channel TEXT NOT NULL CHECK (channel IN ('phone', 'email', 'website')),
    value TEXT NOT NULL CHECK (length(value) >= 1),
    verification TEXT NOT NULL CHECK (verification IN ('source_listed_institutional', 'human_verified')),
    verified_at TEXT,
    CHECK (verification <> 'human_verified' OR verified_at IS NOT NULL),
    CHECK ((hospital_id IS NULL) <> (blood_centre_id IS NULL))
);
CREATE INDEX idx_v2_contact_kind ON v2_contact(kind);
CREATE INDEX idx_v2_contact_hospital ON v2_contact(hospital_id);

CREATE TABLE v2_hospital_capability (
    hospital_id TEXT NOT NULL REFERENCES v2_hospital(hospital_id),
    capability_code TEXT NOT NULL REFERENCES v2_capability(capability_code),
    status TEXT NOT NULL CHECK (status IN ('documented', 'absent', 'unknown', 'conflicting')),
    quantity INTEGER CHECK (quantity IS NULL OR quantity >= 0),
    schedule_id INTEGER REFERENCES v2_schedule(schedule_id),
    coverage_type TEXT CHECK (coverage_type IS NULL OR coverage_type IN ('on_site', 'on_call', 'unknown')),
    last_verified_at TEXT,
    PRIMARY KEY (hospital_id, capability_code)
);
CREATE INDEX idx_v2_hospital_capability_code_status ON v2_hospital_capability(capability_code, status);

CREATE TABLE v2_blood_centre_capability (
    blood_centre_id TEXT NOT NULL REFERENCES v2_blood_centre(blood_centre_id),
    capability_code TEXT NOT NULL REFERENCES v2_capability(capability_code),
    status TEXT NOT NULL CHECK (status IN ('documented', 'absent', 'unknown', 'conflicting')),
    quantity INTEGER CHECK (quantity IS NULL OR quantity >= 0),
    schedule_id INTEGER REFERENCES v2_schedule(schedule_id),
    coverage_type TEXT CHECK (coverage_type IS NULL OR coverage_type IN ('on_site', 'on_call', 'unknown')),
    last_verified_at TEXT,
    PRIMARY KEY (blood_centre_id, capability_code)
);

CREATE TABLE v2_scheme_specialty (
    hospital_id TEXT NOT NULL REFERENCES v2_hospital(hospital_id),
    source_id TEXT NOT NULL REFERENCES v2_source(source_id),
    source_flag TEXT NOT NULL CHECK (source_flag IN (
        'bariatric_surgery', 'cardiology', 'cardiothoracic_surgeries', 'dermatology', 'ent',
        'endocrinology', 'follow_up_procedure', 'gastroenterology', 'general_medicine',
        'general_surgery', 'genitourinary_surgery', 'gynaecology_obstetric_surgery',
        'haemotology', 'hepatology', 'infectious_diseases', 'interventional_cardiology',
        'interventional_radiology', 'medical_oncology', 'neonatology', 'nephrology', 'neurology',
        'neurosurgery', 'ofms', 'ophthalmology_surgeries', 'orthopedics',
        'paediatric_intensive_care', 'paediatric_surgeries', 'paediatrics', 'plastic_surgery',
        'pmr', 'psychiatry', 'pulmonology', 'radiation_oncology', 'rehabilitation', 'rheumatology',
        'spine', 'surgical_gastro_enterology', 'surgical_oncology', 'vascular_surgeries',
        'joint_replacement')),
    listed INTEGER CHECK (listed IS NULL OR listed IN (0, 1)),
    PRIMARY KEY (hospital_id, source_id, source_flag)
);
CREATE INDEX idx_v2_scheme_specialty_source ON v2_scheme_specialty(source_id);

CREATE TABLE v2_designation (
    designation_id INTEGER PRIMARY KEY,
    hospital_id TEXT NOT NULL REFERENCES v2_hospital(hospital_id),
    scheme TEXT NOT NULL CHECK (length(scheme) >= 1),
    level INTEGER CHECK (level IS NULL OR level >= 1),
    status TEXT NOT NULL CHECK (status IN ('listed', 'not_listed', 'unknown', 'conflicting')),
    grade TEXT,
    tpa TEXT,
    directorate TEXT,
    edc_raw TEXT,
    edc_date_raw TEXT,
    source_year INTEGER CHECK (source_year IS NULL OR source_year >= 0)
);
CREATE INDEX idx_v2_designation_hospital ON v2_designation(hospital_id);

CREATE TABLE v2_identity_review (
    review_id TEXT PRIMARY KEY,
    source_id TEXT NOT NULL REFERENCES v2_source(source_id),
    source_record_id TEXT NOT NULL,
    candidate_hospital_ids TEXT NOT NULL DEFAULT '[]',
    reason TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'resolved', 'rejected'))
);
CREATE INDEX idx_v2_identity_review_source ON v2_identity_review(source_id);

CREATE TABLE v2_evidence_link (
    evidence_id TEXT NOT NULL REFERENCES v2_evidence(evidence_id),
    subject_type TEXT NOT NULL CHECK (subject_type IN (
        'hospital', 'hospital_capability', 'designation', 'contact', 'schedule', 'external_id',
        'scheme_specialty', 'blood_centre', 'blood_centre_capability')),
    subject_id TEXT NOT NULL,
    field_path TEXT NOT NULL DEFAULT '',
    status TEXT CHECK (status IS NULL OR status IN (
        'documented', 'unknown', 'conflicting', 'human_verified', 'derived')),
    PRIMARY KEY (evidence_id, subject_type, subject_id, field_path)
);
CREATE INDEX idx_v2_evidence_link_subject ON v2_evidence_link(subject_type, subject_id);

-- Spatial index. Only hospitals with usable coordinates have a row here. The R*Tree cannot hold
-- foreign keys, so v2_hospital_spatial_key carries the FK and maps the integer key back to hospital_id.
CREATE TABLE v2_hospital_spatial_key (
    spatial_id INTEGER PRIMARY KEY,
    hospital_id TEXT NOT NULL UNIQUE REFERENCES v2_hospital(hospital_id)
);

CREATE VIRTUAL TABLE v2_hospital_spatial USING rtree(spatial_id, min_lat, max_lat, min_lon, max_lon);
