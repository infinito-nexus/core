UPDATE crossposter.items
SET
    state = 'dead_lettered',
    attempts = attempts + 1,
    last_error = 'the route was removed',
    next_attempt_at = now(),
    notified_at = now(),
    updated_at = now()
WHERE
    state = 'pending'
    AND payload ->> 'platform' <> ALL(string_to_array(%(platforms)s, ','))
RETURNING source_url;
