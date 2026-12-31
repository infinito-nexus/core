INSERT INTO failover_check (run, seq) VALUES (:'run', 1) ON CONFLICT (run, seq) DO UPDATE SET seq = excluded.seq;
