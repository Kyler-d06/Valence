CREATE TABLE IF NOT EXISTS jobs (
 id INTEGER PRIMARY KEY, request_id TEXT UNIQUE NOT NULL, inputs TEXT NOT NULL,
 current INTEGER
);
CREATE TABLE IF NOT EXISTS attempts (
 id INTEGER PRIMARY KEY, job_id INTEGER NOT NULL REFERENCES jobs,
 input_hash TEXT NOT NULL, state TEXT, step TEXT NOT NULL, reason TEXT,
 revision INTEGER, files TEXT NOT NULL DEFAULT '{}', audit TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS one_running ON attempts(state) WHERE state='running';
CREATE TABLE IF NOT EXISTS transitions (
 id INTEGER PRIMARY KEY, attempt_id INTEGER NOT NULL REFERENCES attempts,
 previous TEXT, state TEXT NOT NULL, reason TEXT NOT NULL,
 at TEXT DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE TABLE IF NOT EXISTS receipts (
 id TEXT PRIMARY KEY, attempt_id INTEGER UNIQUE NOT NULL REFERENCES attempts,
 envelope TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS invalidations (
 receipt_id TEXT PRIMARY KEY REFERENCES receipts, reason TEXT NOT NULL,
 at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS decisions (
 receipt_id TEXT PRIMARY KEY REFERENCES receipts, decision TEXT NOT NULL,
 at TEXT DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE IF NOT EXISTS registry (
 name TEXT PRIMARY KEY, kind TEXT NOT NULL, version INTEGER NOT NULL, title TEXT NOT NULL
);
INSERT OR IGNORE INTO registry VALUES ('greeting','capability',1,'Mock greeting');
INSERT OR IGNORE INTO registry VALUES ('coding','reserved',1,'Coding');
UPDATE registry SET kind='capability',title='Local code factory' WHERE name='coding' AND kind='reserved';
INSERT OR IGNORE INTO registry VALUES ('experimenter','reserved',1,'Experimenter');
INSERT OR IGNORE INTO registry VALUES ('researcher','reserved',1,'Researcher');
INSERT OR IGNORE INTO registry VALUES ('overview','panel',1,'Queue summary');
INSERT OR IGNORE INTO registry VALUES ('jevos','capability',1,'JevOS local review');
CREATE TABLE IF NOT EXISTS escalations (
 receipt_id TEXT PRIMARY KEY REFERENCES receipts,
 report TEXT NOT NULL,
 at TEXT DEFAULT CURRENT_TIMESTAMP
);

INSERT OR IGNORE INTO registry VALUES ('teams','panel',1,'Teams and benchmarks');
CREATE TABLE IF NOT EXISTS team_steps(
 aid INTEGER REFERENCES attempts, seq INTEGER, body TEXT NOT NULL, digest TEXT NOT NULL,
 ok INTEGER NOT NULL, seconds REAL NOT NULL, tokens INTEGER, PRIMARY KEY(aid,seq)
);
CREATE TABLE IF NOT EXISTS team_control(aid INTEGER PRIMARY KEY REFERENCES attempts, command TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS coding_projects (
 id TEXT PRIMARY KEY, name TEXT NOT NULL, manifest TEXT NOT NULL,
 created_at TEXT DEFAULT CURRENT_TIMESTAMP
);
