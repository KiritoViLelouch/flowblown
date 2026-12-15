-- AOI 2.3f · real-world learning path
--
-- Additive only: every statement here adds a column or an index. The identity of a live
-- external selection is NOT written into author_kind, because that column's CHECK cannot
-- be widened on SQLite without rebuilding the table, and rebuilding would cascade through
-- the foreign keys that rule_evidence, learning_job_events and few_shot_examples hold.
-- A separate attribution column keeps `human_verified` meaning exactly what it meant.

ALTER TABLE optimization_events ADD COLUMN draft_author TEXT
    CHECK(draft_author IS NULL OR draft_author IN ('user_selected_draft','user_attested'));

ALTER TABLE optimization_events ADD COLUMN skip_reason TEXT
    CHECK(skip_reason IS NULL OR skip_reason IN (
        'unverified_author','missing_scope','privacy_blocked','insufficient_evidence',
        'source_grant_revoked','unsupported_signal'));

CREATE INDEX events_skip ON optimization_events(local_status,skip_reason);

ALTER TABLE aoi_meta ADD COLUMN learn_selected INTEGER NOT NULL DEFAULT 0
    CHECK(learn_selected IN (0,1));

ALTER TABLE aoi_meta ADD COLUMN learn_attested INTEGER NOT NULL DEFAULT 0
    CHECK(learn_attested IN (0,1));

ALTER TABLE aoi_meta ADD COLUMN cloud_selected INTEGER NOT NULL DEFAULT 0
    CHECK(cloud_selected IN (0,1));

ALTER TABLE aoi_meta ADD COLUMN local_time_assumed INTEGER NOT NULL DEFAULT 0
    CHECK(local_time_assumed IN (0,1));
