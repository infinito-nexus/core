CREATE TABLE mirror (
    at_uri TEXT PRIMARY KEY,
    did TEXT NOT NULL,
    at_cid TEXT NOT NULL,
    origin TEXT NOT NULL,
    mobilizon_event_id TEXT NOT NULL UNIQUE,
    updated_at REAL NOT NULL
);

CREATE INDEX mirror_did ON mirror (did);

CREATE TABLE repo_rev (
    did TEXT PRIMARY KEY,
    rev TEXT NOT NULL
);

CREATE TABLE heartbeat (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    at REAL NOT NULL
);

INSERT INTO mirror (at_uri, did, at_cid, origin, mobilizon_event_id, updated_at)
VALUES
('at://did:plc:alice/community.lexicon.calendar.event/one', 'did:plc:alice', 'c1', 'atproto', '101', 1000.5),
('at://did:plc:alice/community.lexicon.calendar.event/two', 'did:plc:alice', 'c2', 'atproto', '102', 1000.5),
('at://did:plc:berta/community.lexicon.calendar.event/one', 'did:plc:berta', 'c3', 'atproto', '103', 1060.5);

INSERT INTO repo_rev (did, rev) VALUES ('did:plc:alice', 'r2');

INSERT INTO heartbeat (id, at) VALUES (1, 1000.5);
