-- Publish only after every source row is represented. The scoped stats view
-- allows an index-only scan. Keep the GIN predicate inside the security barrier.
CREATE OR REPLACE VIEW hok.chat_search_stats_v1 WITH (security_barrier=true) AS
SELECT message_order,group_id,message_id,source_timestamp,token_count
FROM hok.chat_search_documents
WHERE current_setting('hok.chat_group_scope',true)='*'
   OR group_id=current_setting('hok.chat_group_scope',true);

CREATE OR REPLACE VIEW hok.chat_search_matches_v1 WITH (security_barrier=true) AS
SELECT message_order,group_id,message_id,source_timestamp,terms,token_count
FROM hok.chat_search_documents
WHERE (current_setting('hok.chat_group_scope',true)='*'
       OR group_id=current_setting('hok.chat_group_scope',true))
  AND (terms IS NULL OR terms && NULLIF(current_setting('hok.chat_search_terms',true),'')::text[]);

GRANT SELECT ON hok.chat_search_stats_v1,hok.chat_search_matches_v1 TO hok_chat_reader;
