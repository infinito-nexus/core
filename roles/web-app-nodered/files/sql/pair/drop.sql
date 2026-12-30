DELETE FROM sync.pair WHERE sync = $1 AND kind = $2 AND left_id = $3;
