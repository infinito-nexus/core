CREATE INDEX IF NOT EXISTS run_by_sync ON sync.run (sync, started_at DESC);
