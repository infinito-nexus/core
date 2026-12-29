WITH instance AS (
    SELECT
        pg_is_in_recovery() AS follows,
        GREATEST(
            (SELECT timeline_id FROM pg_control_checkpoint()),
            (SELECT min_recovery_end_timeline FROM pg_control_recovery()),
            (SELECT received_tli FROM pg_stat_wal_receiver)
        ) AS replayed_timeline
),

wal AS (
    SELECT
        follows,
        CASE
            WHEN follows THEN replayed_timeline::bigint
            ELSE ('x' || LEFT(pg_walfile_name(pg_current_wal_insert_lsn()), 8))::bit(32)::bigint
        END AS timeline,
        CASE
            WHEN follows THEN GREATEST(pg_last_wal_receive_lsn(), pg_last_wal_replay_lsn())
            ELSE pg_current_wal_insert_lsn()
        END - '0/0'::pg_lsn AS position
    FROM instance
)

SELECT CONCAT_WS(' ', LPAD(timeline::text, 10, '0'), (NOT follows)::int, LPAD(position::text, 20, '0'))
FROM wal;
