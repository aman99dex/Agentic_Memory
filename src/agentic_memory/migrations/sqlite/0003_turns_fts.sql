-- 0003: search the original conversations by their words (ADR 0025). Postgres has had the
-- matching index (turns_tsv_gin) since its 0001. Turns are never edited, so no update trigger.
CREATE VIRTUAL TABLE turns_fts USING fts5(
    user_text, assistant_text, content='turns', content_rowid='id', tokenize='porter unicode61'
);
CREATE TRIGGER turns_fts_insert AFTER INSERT ON turns BEGIN
    INSERT INTO turns_fts (rowid, user_text, assistant_text)
        VALUES (new.id, new.user_text, new.assistant_text);
END;
CREATE TRIGGER turns_fts_delete AFTER DELETE ON turns BEGIN
    INSERT INTO turns_fts (turns_fts, rowid, user_text, assistant_text)
        VALUES ('delete', old.id, old.user_text, old.assistant_text);
END;
INSERT INTO turns_fts (turns_fts) VALUES ('rebuild');  -- index the turns already stored
