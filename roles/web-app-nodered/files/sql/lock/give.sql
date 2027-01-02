SELECT pg_advisory_unlock(hashtextextended('sync.' || $1::text, 0));
