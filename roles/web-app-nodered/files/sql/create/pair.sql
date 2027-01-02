CREATE TABLE IF NOT EXISTS sync.pair (
    sync text NOT NULL,
    kind text NOT NULL,
    left_id text NOT NULL,
    right_id text NOT NULL,
    known jsonb NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (sync, kind, left_id),
    UNIQUE (sync, kind, right_id)
);
