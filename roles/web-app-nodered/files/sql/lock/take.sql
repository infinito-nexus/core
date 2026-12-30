SELECT pg_try_advisory_lock(hashtextextended('sync.' || $1::text, 0)) AS held;
