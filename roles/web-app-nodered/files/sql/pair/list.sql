SELECT left_id, right_id, known FROM sync.pair WHERE sync = $1 AND kind = $2 ORDER BY left_id;
