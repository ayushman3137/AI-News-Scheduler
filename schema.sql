PRAGMA foreign_keys=ON;
BEGIN IMMEDIATE;
CREATE TABLE sources(
 id INTEGER PRIMARY KEY, name TEXT NOT NULL, feed_url TEXT NOT NULL UNIQUE,
 allowed_hosts TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1)),
 etag TEXT, modified TEXT);
CREATE TABLE runs(
 slot INTEGER PRIMARY KEY, started INTEGER NOT NULL, finished INTEGER,
 coverage TEXT CHECK(coverage IN ('complete','partial','failed')),
 state TEXT NOT NULL CHECK(state IN ('running','ready','accepted','failed','missed')),
 lease_until INTEGER, owner_token TEXT);
CREATE TABLE checks(
 slot INTEGER REFERENCES runs NOT NULL, source_id INTEGER REFERENCES sources NOT NULL,
 status TEXT NOT NULL, candidates INTEGER NOT NULL DEFAULT 0, reason TEXT,
 PRIMARY KEY(slot,source_id));
CREATE TABLE stories(
 id INTEGER PRIMARY KEY, event_key TEXT NOT NULL UNIQUE, first_seen INTEGER NOT NULL);
CREATE TABLE articles(
 id INTEGER PRIMARY KEY, source_id INTEGER NOT NULL REFERENCES sources,
 story_id INTEGER REFERENCES stories, url TEXT NOT NULL UNIQUE,
 title TEXT NOT NULL, published INTEGER, time_evidence TEXT, summary TEXT,
 seen INTEGER NOT NULL, verdict TEXT NOT NULL CHECK(verdict IN ('held','eligible','excluded')),
 reason TEXT, CHECK(verdict!='eligible' OR (story_id IS NOT NULL AND published IS NOT NULL
 AND time_evidence IS NOT NULL AND length(trim(coalesce(summary,'')))>0)),
 UNIQUE(id,story_id));
CREATE INDEX recent ON articles(verdict,published DESC);
CREATE TABLE outbox(
 slot INTEGER PRIMARY KEY REFERENCES runs, send_key TEXT NOT NULL UNIQUE, payload BLOB NOT NULL,
 status TEXT NOT NULL CHECK(status IN ('pending','unknown','accepted','rejected','delivered','bounced')),
 provider_id TEXT UNIQUE, attempts INTEGER NOT NULL DEFAULT 0, next_try INTEGER, last_error TEXT);
CREATE TABLE items(
 slot INTEGER NOT NULL REFERENCES outbox, story_id INTEGER NOT NULL REFERENCES stories,
 article_id INTEGER NOT NULL, position INTEGER NOT NULL CHECK(position>0),
 PRIMARY KEY(slot,position), UNIQUE(story_id),
 FOREIGN KEY(article_id,story_id) REFERENCES articles(id,story_id));
CREATE TRIGGER eligible_item BEFORE INSERT ON items
WHEN NOT EXISTS (SELECT 1 FROM articles WHERE id=NEW.article_id AND verdict='eligible'
 AND published>NEW.slot-86400 AND published<=NEW.slot)
BEGIN SELECT RAISE(ABORT,'ineligible article'); END;
PRAGMA user_version=1;
COMMIT;
