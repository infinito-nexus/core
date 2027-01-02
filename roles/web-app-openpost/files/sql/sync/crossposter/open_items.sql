SELECT *
FROM crossposter.items
WHERE
    payload ->> 'platform' = $1
    AND (
        state IN ('pending', 'drafted', 'submitted')
        OR (state IN ('failed', 'dead_lettered') AND notified_at IS NULL)
    )
ORDER BY id;
