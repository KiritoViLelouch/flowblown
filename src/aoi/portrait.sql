-- Independent extension version. The host AOI schema remains readable by version 6.
CREATE TABLE IF NOT EXISTS portrait_policy (
    id INTEGER PRIMARY KEY CHECK (id=1),
    extension_version INTEGER NOT NULL CHECK(extension_version=1),
    portrait_learn INTEGER NOT NULL DEFAULT 0 CHECK(portrait_learn IN (0,1)),
    portrait_drafts INTEGER NOT NULL DEFAULT 0 CHECK(portrait_drafts IN (0,1)),
    portrait_apply INTEGER NOT NULL DEFAULT 0 CHECK(portrait_apply IN (0,1)),
    portrait_revision INTEGER NOT NULL DEFAULT 0
);

INSERT OR IGNORE INTO portrait_policy (id,extension_version) VALUES (1,1);

CREATE TABLE IF NOT EXISTS portrait_samples (
    scope TEXT NOT NULL,
    sample_group TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    source TEXT NOT NULL CHECK(source IN ('edit','feedback','draft')),
    captured TEXT NOT NULL,
    source_revision INTEGER NOT NULL,
    features TEXT NOT NULL,
    PRIMARY KEY(scope, sample_group),
    UNIQUE(scope, fingerprint)
);

CREATE TABLE IF NOT EXISTS portrait_choices (
    scope TEXT NOT NULL,
    feature TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('approved','manual','forgotten')),
    PRIMARY KEY(scope, feature)
);

CREATE TABLE IF NOT EXISTS portrait_notes (
    scope TEXT NOT NULL,
    field TEXT NOT NULL,
    text TEXT NOT NULL,
    PRIMARY KEY(scope, field)
);

CREATE TABLE IF NOT EXISTS portrait_impressions (
    id TEXT PRIMARY KEY NOT NULL,
    scope TEXT NOT NULL,
    field TEXT NOT NULL CHECK(field IN ('identity','preference','domain','goal','avoid','style')),
    text TEXT NOT NULL CHECK(length(text) BETWEEN 1 AND 200),
    fingerprint TEXT NOT NULL,
    sources TEXT NOT NULL,
    confirmed INTEGER NOT NULL DEFAULT 0 CHECK(confirmed IN (0,1)),
    paused INTEGER NOT NULL DEFAULT 0 CHECK(paused IN (0,1)),
    style TEXT,
    UNIQUE(scope, fingerprint),
    CHECK(style IS NULL OR (field='style' AND confirmed=1))
);

-- Separate trigger names keep older installations and rollback builds compatible.
CREATE TRIGGER IF NOT EXISTS portrait_clear_impressions AFTER UPDATE OF last_injection ON aoi_meta
WHEN NEW.last_injection IS NULL AND NEW.enabled=0
BEGIN
    DELETE FROM portrait_impressions;
END;

CREATE TRIGGER IF NOT EXISTS portrait_revoke_impression_styles AFTER UPDATE OF allow_local ON source_grants
WHEN OLD.namespace='optimizer:live' AND OLD.allow_local=1 AND NEW.allow_local=0
BEGIN
    UPDATE portrait_impressions SET style=NULL WHERE style IS NOT NULL;
END;

-- Also honor source revocation and a full AOI clear performed by the v6 application.
CREATE TRIGGER IF NOT EXISTS portrait_revoke_live AFTER UPDATE OF allow_local ON source_grants
WHEN OLD.namespace='optimizer:live' AND OLD.allow_local=1 AND NEW.allow_local=0
BEGIN
    DELETE FROM portrait_samples;
    DELETE FROM portrait_choices WHERE status='approved';
    UPDATE portrait_policy SET portrait_apply=0,portrait_revision=portrait_revision+1 WHERE id=1;
END;

CREATE TRIGGER IF NOT EXISTS portrait_clear_aoi AFTER UPDATE OF last_injection ON aoi_meta
WHEN NEW.last_injection IS NULL AND NEW.enabled=0
BEGIN
    DELETE FROM portrait_samples;
    DELETE FROM portrait_choices;
    DELETE FROM portrait_notes;
    UPDATE portrait_policy SET portrait_learn=0,portrait_drafts=0,portrait_apply=0,
                               portrait_revision=portrait_revision+1 WHERE id=1;
END;
