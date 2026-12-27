BEGIN IMMEDIATE;
CREATE INDEX article_story ON articles(story_id);
CREATE INDEX outbox_retry ON outbox(status, next_try);
PRAGMA user_version=2;
COMMIT;
