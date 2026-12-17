CREATE EXTENSION IF NOT EXISTS postgis;

CREATE TABLE IF NOT EXISTS vessels (
    id BIGSERIAL PRIMARY KEY,
    mmsi VARCHAR(20) NOT NULL UNIQUE,
    vessel_name VARCHAR(150),
    imo_number VARCHAR(20),
    vessel_type VARCHAR(50),
    flag_country VARCHAR(80),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS ais_records (
    id BIGSERIAL PRIMARY KEY,
    vessel_id BIGINT NOT NULL REFERENCES vessels(id),
    recorded_at TIMESTAMPTZ NOT NULL,
    latitude DOUBLE PRECISION NOT NULL,
    longitude DOUBLE PRECISION NOT NULL,
    speed_knots DOUBLE PRECISION,
    heading DOUBLE PRECISION,
    position GEOGRAPHY(POINT, 4326),
    source VARCHAR(80) NOT NULL DEFAULT 'Demo',
    data_quality JSONB NOT NULL DEFAULT '{}'::jsonb
);

CREATE INDEX IF NOT EXISTS idx_ais_records_vessel_time
    ON ais_records (vessel_id, recorded_at DESC);
CREATE INDEX IF NOT EXISTS idx_ais_records_position
    ON ais_records USING GIST (position);

CREATE TABLE IF NOT EXISTS oil_spills (
    id BIGSERIAL PRIMARY KEY,
    incident_code VARCHAR(50) NOT NULL UNIQUE,
    detection_time TIMESTAMPTZ NOT NULL,
    latitude DOUBLE PRECISION NOT NULL,
    longitude DOUBLE PRECISION NOT NULL,
    area_km2 DOUBLE PRECISION,
    confidence_score DOUBLE PRECISION,
    status VARCHAR(30) NOT NULL DEFAULT 'Unverified',
    location GEOGRAPHY(POINT, 4326)
);

CREATE INDEX IF NOT EXISTS idx_oil_spills_location
    ON oil_spills USING GIST (location);

CREATE TABLE IF NOT EXISTS satellite_scenes (
    id BIGSERIAL PRIMARY KEY,
    provider VARCHAR(50) NOT NULL,
    satellite_name VARCHAR(100),
    scene_id TEXT NOT NULL UNIQUE,
    acquisition_time TIMESTAMPTZ,
    ingestion_time TIMESTAMPTZ NOT NULL DEFAULT now(),
    product_type VARCHAR(50),
    processing_status VARCHAR(30) NOT NULL DEFAULT 'Discovered',
    geometry GEOMETRY(Geometry, 4326),
    asset_metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    download_status VARCHAR(30) NOT NULL DEFAULT 'NotStarted',
    download_progress SMALLINT NOT NULL DEFAULT 0,
    download_job_id TEXT,
    download_path TEXT,
    download_error TEXT,
    download_started_at TIMESTAMPTZ,
    download_completed_at TIMESTAMPTZ,
    s3_key TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_satellite_scenes_geometry
    ON satellite_scenes USING GIST (geometry);

CREATE TABLE IF NOT EXISTS spill_predictions (
    id BIGSERIAL PRIMARY KEY,
    spill_id BIGINT REFERENCES oil_spills(id),
    model_name VARCHAR(100),
    model_version VARCHAR(50),
    confidence_score DOUBLE PRECISION,
    predicted_area_km2 DOUBLE PRECISION,
    image_s3_key TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS detection_candidates (
    id BIGSERIAL PRIMARY KEY,
    scene_id TEXT REFERENCES satellite_scenes(scene_id) ON DELETE SET NULL,
    source_path TEXT NOT NULL,
    candidate_rank INTEGER NOT NULL,
    experimental_score DOUBLE PRECISION NOT NULL,
    area_pixels DOUBLE PRECISION,
    area_km2 DOUBLE PRECISION,
    centroid geometry(Point, 4326),
    boundary geometry(Geometry, 4326),
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    validation_status VARCHAR(30) NOT NULL DEFAULT 'Unreviewed',
    processed_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (scene_id, candidate_rank, source_path)
);

CREATE INDEX IF NOT EXISTS idx_detection_candidates_centroid
    ON detection_candidates USING GIST (centroid);
CREATE INDEX IF NOT EXISTS idx_detection_candidates_boundary
    ON detection_candidates USING GIST (boundary);
CREATE INDEX IF NOT EXISTS idx_detection_candidates_scene_rank
    ON detection_candidates (scene_id, candidate_rank);

CREATE TABLE IF NOT EXISTS environmental_observations (
    id BIGSERIAL PRIMARY KEY,
    source VARCHAR(100) NOT NULL,
    observed_at TIMESTAMPTZ NOT NULL,
    latitude DOUBLE PRECISION NOT NULL CHECK (latitude BETWEEN -90 AND 90),
    longitude DOUBLE PRECISION NOT NULL CHECK (longitude BETWEEN -180 AND 180),
    location geography(Point, 4326) NOT NULL,
    wind_speed_m_s DOUBLE PRECISION,
    wind_direction_degrees DOUBLE PRECISION,
    current_speed_m_s DOUBLE PRECISION,
    current_direction_degrees DOUBLE PRECISION,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (source, observed_at, latitude, longitude)
);

CREATE INDEX IF NOT EXISTS idx_environmental_observations_location_time
    ON environmental_observations USING GIST (location);
CREATE INDEX IF NOT EXISTS idx_environmental_observations_time
    ON environmental_observations (observed_at DESC);

CREATE TABLE IF NOT EXISTS drift_predictions (
    id BIGSERIAL PRIMARY KEY,
    candidate_id BIGINT NOT NULL REFERENCES detection_candidates(id) ON DELETE CASCADE,
    model_name VARCHAR(100) NOT NULL,
    model_version VARCHAR(50) NOT NULL,
    trajectory geometry(LineString, 4326) NOT NULL,
    source_region geometry(Polygon, 4326),
    start_time TIMESTAMPTZ NOT NULL,
    end_time TIMESTAMPTZ NOT NULL,
    uncertainty_metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    input_metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_drift_predictions_trajectory
    ON drift_predictions USING GIST (trajectory);

CREATE TABLE IF NOT EXISTS vessel_attribution_analyses (
    id BIGSERIAL PRIMARY KEY,
    candidate_id BIGINT NOT NULL REFERENCES detection_candidates(id) ON DELETE CASCADE,
    vessel_id BIGINT NOT NULL REFERENCES vessels(id) ON DELETE CASCADE,
    experimental_score DOUBLE PRECISION NOT NULL,
    evidence JSONB NOT NULL DEFAULT '{}'::jsonb,
    investigation_status VARCHAR(30) NOT NULL DEFAULT 'Unreviewed',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (candidate_id, vessel_id)
);

CREATE TABLE IF NOT EXISTS satellite_assets (
    id BIGSERIAL PRIMARY KEY,
    scene_id TEXT NOT NULL REFERENCES satellite_scenes(scene_id) ON DELETE CASCADE,
    polarization VARCHAR(10) NOT NULL CHECK (polarization IN ('vv', 'vh')),
    asset_url TEXT NOT NULL,
    download_status VARCHAR(30) NOT NULL DEFAULT 'NotStarted',
    download_progress SMALLINT NOT NULL DEFAULT 0,
    download_job_id TEXT,
    download_path TEXT,
    download_error TEXT,
    asset_metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    download_started_at TIMESTAMPTZ,
    download_completed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (scene_id, polarization)
);

CREATE INDEX IF NOT EXISTS idx_satellite_assets_scene
    ON satellite_assets (scene_id);

CREATE INDEX IF NOT EXISTS idx_satellite_assets_status
    ON satellite_assets (download_status);
