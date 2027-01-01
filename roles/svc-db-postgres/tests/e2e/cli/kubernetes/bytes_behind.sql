SELECT (pg_current_wal_lsn() - :'received'::pg_lsn)::bigint;
