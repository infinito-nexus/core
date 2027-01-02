SELECT pg_try_advisory_xact_lock(hashtextextended('sync.' || %(sync)s::text, 0))::int AS rests;
