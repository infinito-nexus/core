SELECT max(finished_at) AS finished_at FROM sync.run WHERE sync = $1;
