SELECT pg_advisory_lock(4103270041);

DELETE FROM crossposter.cursors WHERE route = :'route';

\echo held

SELECT pg_sleep(:'seconds');
