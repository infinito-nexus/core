INSERT INTO sync.value (sync, name, value)
VALUES ($1, $2, $3)
ON CONFLICT (sync, name) DO UPDATE SET value = excluded.value, updated_at = now();
