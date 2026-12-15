ALTER TABLE aoi_meta ADD COLUMN target_ai TEXT;
INSERT INTO source_grants(namespace,allow_local) VALUES('aoi:curated',1) ON CONFLICT(namespace) DO NOTHING;
