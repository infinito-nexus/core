SELECT key, revision, state, tries, error, next_try_at, mailed_at
FROM sync.item
WHERE sync = $1
ORDER BY key;
