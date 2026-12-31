\set ON_ERROR_STOP on

COPY (
    SELECT pid
    FROM pg_stat_activity
    WHERE backend_type = 'walreceiver'
      AND wait_event = 'LibpqwalreceiverConnect'
      AND backend_start < now() - make_interval(secs => :connect_seconds)
) TO PROGRAM :'program';
