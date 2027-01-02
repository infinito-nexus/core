CREATE TABLE IF NOT EXISTS sync.value (
    sync text NOT NULL,
    name text NOT NULL,
    value jsonb NOT NULL,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (sync, name)
);
