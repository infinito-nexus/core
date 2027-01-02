SELECT cause, started_at, finished_at, changes, errors, message
FROM sync.run
WHERE sync = $1
ORDER BY started_at DESC, id DESC
LIMIT $2;
