SELECT json_build_object(
    'at', clock_timestamp(),
    'writer', NOT pg_is_in_recovery(),
    'synchronous_standby_names', current_setting('synchronous_standby_names'),
    'sessions', (
        SELECT json_agg(to_json(session))
        FROM (
            SELECT
                pid, client_addr, client_port, backend_start, xact_start, query_start, state_change,
                state, wait_event_type, wait_event, backend_xid, pg_blocking_pids(pid) AS blocked_by,
                application_name, CASE WHEN application_name = 'psql' THEN query END AS query
            FROM pg_stat_activity
            WHERE backend_type = 'client backend' AND datname = current_database() AND pid <> pg_backend_pid()
            ORDER BY backend_start
        ) AS session
    ),
    'replicas', (
        SELECT json_agg(to_json(replica))
        FROM (
            SELECT
                application_name, client_addr, client_port, backend_start, state, sync_state,
                sent_lsn, write_lsn, flush_lsn, replay_lsn, reply_time
            FROM pg_stat_replication
        ) AS replica
    ),
    'receiver', (
        SELECT to_json(receiver)
        FROM (
            SELECT status, sender_host, flushed_lsn, last_msg_receipt_time, latest_end_time
            FROM pg_stat_wal_receiver
        ) AS receiver
    )
);
SELECT json_build_object('rows', json_agg(to_json(found)))
FROM (
    SELECT run, seq, xmin, xmax, ctid
    FROM failover_check
    WHERE starts_with(run, :'round' || '-') AND run NOT IN (:'round' || '-writer', :'round' || '-cut')
) AS found;
