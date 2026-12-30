CREATE TABLE IF NOT EXISTS sync.item (
    sync text NOT NULL,
    key text NOT NULL,
    revision text NOT NULL,
    state text NOT NULL CHECK (state IN ('waiting', 'failed')),
    tries integer NOT NULL,
    error text NOT NULL,
    next_try_at timestamptz NOT NULL,
    mailed_at timestamptz,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (sync, key)
);
