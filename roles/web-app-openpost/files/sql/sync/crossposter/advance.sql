WITH queued AS (
    INSERT INTO crossposter.items (
        route, source_uri, source_url, target, network, state, payload
    )
    SELECT
        $1,
        entry.payload ->> 'uri',
        entry.payload ->> 'url',
        entry.target,
        entry.network,
        'pending',
        entry.payload
    FROM jsonb_to_recordset($4::jsonb) AS entry (
        target text, network text, payload jsonb
    )
    ON CONFLICT (source_uri, target) DO NOTHING
)

INSERT INTO crossposter.cursors (route, source, cursor)
VALUES ($1, $2, $3)
ON CONFLICT (route) DO UPDATE
    SET source = excluded.source, cursor = excluded.cursor, updated_at = now();
