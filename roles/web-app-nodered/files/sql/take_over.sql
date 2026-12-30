WITH first_time AS (
    INSERT INTO sync.value (sync, name, value)
    VALUES ($1, 'taken over', to_jsonb(now()))
    ON CONFLICT (sync, name) DO NOTHING
    RETURNING sync
),

pairs AS (
    INSERT INTO sync.pair (sync, kind, left_id, right_id, known)
    SELECT
        first_time.sync,
        earlier.kind,
        earlier.left_id,
        earlier.right_id,
        earlier.known
    FROM first_time
    CROSS JOIN jsonb_to_recordset($2::jsonb) AS earlier (kind text, left_id text, right_id text, known jsonb)
    ON CONFLICT DO NOTHING
),

named_values AS (
    INSERT INTO sync.value (sync, name, value)
    SELECT
        first_time.sync,
        earlier.name,
        earlier.value
    FROM first_time
    CROSS JOIN jsonb_to_recordset($3::jsonb) AS earlier (name text, value jsonb)
    ON CONFLICT (sync, name) DO NOTHING
)

SELECT first_time.sync FROM first_time;
