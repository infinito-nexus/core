INSERT INTO sync.run (sync, cause, started_at) VALUES ($1, $2, $3) RETURNING id;
