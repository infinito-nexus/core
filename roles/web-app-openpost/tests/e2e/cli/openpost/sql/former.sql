SELECT pg_advisory_lock(4103270041);

\echo held

SELECT pg_sleep(:'seconds');
