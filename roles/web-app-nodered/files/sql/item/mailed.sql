UPDATE sync.item SET mailed_at = now()
WHERE sync = $1 AND state = 'failed' AND (key, revision) IN (SELECT * FROM unnest($2::text[], $3::text[]));
