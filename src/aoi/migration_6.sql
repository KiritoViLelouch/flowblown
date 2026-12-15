-- AOI 2.3f release candidate.
-- Sending personal examples is its own decision, separate from keeping them locally.

ALTER TABLE aoi_meta ADD COLUMN personal_send INTEGER NOT NULL DEFAULT 0
    CHECK(personal_send IN (0,1));
