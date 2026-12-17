CREATE TABLE IF NOT EXISTS detection_runs (
    id TEXT PRIMARY KEY,
    scene_id TEXT REFERENCES satellite_scenes(scene_id) ON DELETE SET NULL,
    source_path TEXT NOT NULL,
    status VARCHAR(30) NOT NULL,
    candidate_count INTEGER,
    started_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    completed_at TIMESTAMPTZ,
    error TEXT,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb
);

ALTER TABLE detection_candidates
    ADD COLUMN IF NOT EXISTS run_id TEXT REFERENCES detection_runs(id) ON DELETE SET NULL;

CREATE INDEX IF NOT EXISTS idx_detection_runs_scene_started
    ON detection_runs (scene_id, started_at DESC);
CREATE INDEX IF NOT EXISTS idx_detection_candidates_run_rank
    ON detection_candidates (run_id, candidate_rank);
