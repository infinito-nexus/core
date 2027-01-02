UPDATE crossposter.items
SET
    state = 'pending',
    resends = resends + 1,
    publication_id = '',
    attempts = $2,
    last_error = $3,
    next_attempt_at = $4,
    updated_at = now()
WHERE id = $1;
