CREATE VIRTUAL TABLE IF NOT EXISTS few_shot_fts USING fts5(search_text, content='few_shot_examples', content_rowid='id', tokenize='trigram');
CREATE TRIGGER IF NOT EXISTS aoi_example_insert AFTER INSERT ON few_shot_examples BEGIN
    INSERT INTO few_shot_fts(rowid,search_text) VALUES(new.id,new.search_text);
END;
CREATE TRIGGER IF NOT EXISTS aoi_example_delete AFTER DELETE ON few_shot_examples BEGIN
    INSERT INTO few_shot_fts(few_shot_fts,rowid,search_text) VALUES('delete',old.id,old.search_text);
END;
CREATE TRIGGER IF NOT EXISTS aoi_example_update AFTER UPDATE ON few_shot_examples BEGIN
    INSERT INTO few_shot_fts(few_shot_fts,rowid,search_text) VALUES('delete',old.id,old.search_text);
    INSERT INTO few_shot_fts(rowid,search_text) VALUES(new.id,new.search_text);
END;
INSERT INTO few_shot_fts(few_shot_fts) VALUES('rebuild');
