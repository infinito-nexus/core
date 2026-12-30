INSERT INTO sync.item (sync, key, revision, state, tries, error, next_try_at)
VALUES ($1, $2, $3, $4, $5, $6, $7)
ON CONFLICT (sync, key) DO UPDATE SET
    revision = excluded.revision,
    state = excluded.state,
    tries = excluded.tries,
    error = excluded.error,
    next_try_at = excluded.next_try_at,
    mailed_at = CASE WHEN sync.item.revision = excluded.revision THEN sync.item.mailed_at END,
    updated_at = now();
