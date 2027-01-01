SELECT JSON_OBJECT(
    'at', NOW(6),
    'read_only', @@GLOBAL.read_only,
    'position', @@GLOBAL.gtid_binlog_pos,
    'replicas_that_confirm', (
        SELECT variable_value FROM information_schema.global_status
        WHERE variable_name = 'Rpl_semi_sync_master_clients'
    ),
    'writes_that_wait', (
        SELECT variable_value FROM information_schema.global_status
        WHERE variable_name = 'Rpl_semi_sync_master_wait_sessions'
    )
);
SELECT JSON_OBJECT(
    'id', id, 'user', user, 'host', host, 'command', command, 'milliseconds', time_ms, 'state', state
)
FROM information_schema.processlist
WHERE db = DATABASE() AND id <> CONNECTION_ID();
SELECT JSON_OBJECT(
    'receives', slave_io_running, 'applies', slave_sql_running,
    'received', gtid_io_pos, 'applied', gtid_slave_pos,
    'error_receiving', last_io_error, 'error_applying', last_sql_error
)
FROM information_schema.slave_status;
SELECT JSON_OBJECT('run', run, 'seq', seq)
FROM failover_check
WHERE
    run LIKE CONCAT(@round, '-%')
    AND run NOT IN (CONCAT(@round, '-writer'), CONCAT(@round, '-cut'));
