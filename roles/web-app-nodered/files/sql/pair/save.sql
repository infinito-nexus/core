INSERT INTO sync.pair (sync, kind, left_id, right_id, known)
VALUES ($1, $2, $3, $4, $5)
ON CONFLICT (sync, kind, left_id) DO UPDATE
    SET right_id = excluded.right_id, known = excluded.known, updated_at = now();
