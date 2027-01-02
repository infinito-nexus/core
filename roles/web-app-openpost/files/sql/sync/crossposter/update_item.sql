UPDATE crossposter.items
SET
    state = $2,
    publication_id = $3,
    attempts = $4,
    last_error = $5,
    next_attempt_at = $6,
    updated_at = now()
WHERE id = $1;
