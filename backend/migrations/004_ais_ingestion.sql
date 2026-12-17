
-- Slicktrace: AIS ingestion metadata
-- Additive only. Preserves all existing AIS records.

ALTER TABLE ais_records
    ADD COLUMN IF NOT EXISTS event_id VARCHAR(100),
    ADD COLUMN IF NOT EXISTS provider_license VARCHAR(150),
    ADD COLUMN IF NOT EXISTS attribution TEXT,
    ADD COLUMN IF NOT EXISTS synthesized BOOLEAN,
    ADD COLUMN IF NOT EXISTS message_type VARCHAR(100);

CREATE UNIQUE INDEX IF NOT EXISTS
    idx_ais_records_event_id
ON ais_records (event_id)
WHERE event_id IS NOT NULL;

CREATE INDEX IF NOT EXISTS
    idx_ais_records_vessel_recorded
ON ais_records (vessel_id, recorded_at DESC);

CREATE INDEX IF NOT EXISTS
    idx_ais_records_position
ON ais_records USING GIST (position);
