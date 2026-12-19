-- name: create_seen
CREATE TABLE IF NOT EXISTS seen (delivery TEXT PRIMARY KEY, at INTEGER NOT NULL);

-- name: create_seen_body
CREATE TABLE IF NOT EXISTS seen_body (digest TEXT PRIMARY KEY, at INTEGER NOT NULL);

-- name: forget_seen
DELETE FROM seen WHERE at < ?;

-- name: forget_seen_body
DELETE FROM seen_body WHERE at < ?;

-- name: remember_seen
INSERT INTO seen (delivery, at) VALUES (?, ?);

-- name: remember_seen_body
INSERT INTO seen_body (digest, at) VALUES (?, ?);
