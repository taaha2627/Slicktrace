-- Additive migration: preserves all existing vessels, AIS rows, incidents, and scenes.
CREATE EXTENSION IF NOT EXISTS postgis;

ALTER TABLE satellite_scenes
    ADD COLUMN IF NOT EXISTS geometry geometry(Geometry, 4326),
    ADD COLUMN IF NOT EXISTS asset_metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    ADD COLUMN IF NOT EXISTS download_status VARCHAR(30) NOT NULL DEFAULT 'NotStarted',
    ADD COLUMN IF NOT EXISTS download_path TEXT,
    ADD COLUMN IF NOT EXISTS download_error TEXT,
    ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT now();

CREATE INDEX IF NOT EXISTS idx_satellite_scenes_geometry
    ON satellite_scenes USING GIST (geometry);

ALTER TABLE ais_records
    ADD COLUMN IF NOT EXISTS source VARCHAR(80) NOT NULL DEFAULT 'Demo',
    ADD COLUMN IF NOT EXISTS data_quality JSONB NOT NULL DEFAULT '{}'::jsonb;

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
