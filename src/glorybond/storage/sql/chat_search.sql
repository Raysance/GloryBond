-- Install as the archive owner, then run the bounded backfill. No message bodies
-- or new model SQL grants. A NULL token array means "read this change live".
CREATE TABLE IF NOT EXISTS hok.chat_search_documents (
    message_order bigint PRIMARY KEY REFERENCES hok.group_chat_messages(message_order)
        ON DELETE CASCADE ON UPDATE CASCADE,
    group_id text NOT NULL,
    message_id text NOT NULL,
    source_timestamp bigint NOT NULL,
    terms text[],
    token_count integer GENERATED ALWAYS AS (cardinality(terms)) STORED
);

CREATE INDEX IF NOT EXISTS chat_search_postings ON hok.chat_search_documents USING gin (terms);
CREATE INDEX IF NOT EXISTS chat_search_pending ON hok.chat_search_documents (message_order)
    WHERE terms IS NULL;
CREATE INDEX IF NOT EXISTS chat_search_stats ON hok.chat_search_documents (group_id,source_timestamp)
    INCLUDE (token_count);

-- Raw imports and edits outside the bot also participate. Never leave an old
-- posting searchable after changing a body, timestamp or group.
CREATE OR REPLACE FUNCTION hok.invalidate_chat_search() RETURNS trigger
LANGUAGE plpgsql SET search_path = pg_catalog AS $$
BEGIN
    IF TG_OP = 'UPDATE' AND
       (OLD.message_text, OLD.group_id, OLD.message_id, OLD.source_timestamp)
       IS NOT DISTINCT FROM
       (NEW.message_text, NEW.group_id, NEW.message_id, NEW.source_timestamp) THEN
        RETURN NEW;
    END IF;
    INSERT INTO hok.chat_search_documents(message_order,group_id,message_id,source_timestamp)
    VALUES (NEW.message_order,NEW.group_id,NEW.message_id,NEW.source_timestamp)
    ON CONFLICT (message_order) DO UPDATE SET
        group_id=excluded.group_id,message_id=excluded.message_id,
        source_timestamp=excluded.source_timestamp,terms=NULL;
    RETURN NEW;
END
$$;

CREATE OR REPLACE TRIGGER chat_search_invalidate
AFTER INSERT OR UPDATE ON hok.group_chat_messages
FOR EACH ROW EXECUTE FUNCTION hok.invalidate_chat_search();
