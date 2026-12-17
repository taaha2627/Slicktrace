ALTER TABLE satellite_scenes
    ADD COLUMN IF NOT EXISTS download_progress SMALLINT NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS download_job_id TEXT,
    ADD COLUMN IF NOT EXISTS download_started_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS download_completed_at TIMESTAMPTZ;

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
CREATE INDEX IF NOT EXISTS idx_drift_predictions_candidate_time
    ON drift_predictions (candidate_id, created_at DESC);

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
