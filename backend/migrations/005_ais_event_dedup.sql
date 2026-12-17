-- Correct Open Waters AIS event deduplication.
-- Preserve repeated observations when the event timestamp differs.

DROP INDEX IF EXISTS idx_ais_records_event_id;

CREATE UNIQUE INDEX IF NOT EXISTS idx_ais_records_event_time
ON ais_records (event_id, recorded_at)
WHERE event_id IS NOT NULL;