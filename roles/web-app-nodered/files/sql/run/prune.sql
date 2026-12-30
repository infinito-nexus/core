DELETE FROM sync.run WHERE started_at < $1;
