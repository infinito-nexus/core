CREATE TABLE IF NOT EXISTS sync.run (
    id bigserial PRIMARY KEY,
    sync text NOT NULL,
    cause text NOT NULL,
    started_at timestamptz NOT NULL,
    finished_at timestamptz,
    changes integer NOT NULL DEFAULT 0,
    errors integer NOT NULL DEFAULT 0,
    message text NOT NULL DEFAULT ''
);
