-- AOI 2.3f final integration.
-- Personal examples are discovered from verified edits. A deleted example has to stay
-- deleted, so its content key is remembered here instead of being recreated by the next
-- discovery pass. Additive only.

ALTER TABLE aoi_meta ADD COLUMN personal_examples INTEGER NOT NULL DEFAULT 0
    CHECK(personal_examples IN (0,1));

CREATE TABLE example_tombstones (
    content_key TEXT PRIMARY KEY,
    deleted_at TEXT NOT NULL
);
