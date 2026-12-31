\set ON_ERROR_STOP on

SELECT count(*)
FROM (
    SELECT pg_terminate_backend(pid)
    FROM pg_stat_activity
    WHERE usename = :'login'
      AND backend_start < coalesce(nullif(:'since', '')::timestamptz, now())
) AS closed;
