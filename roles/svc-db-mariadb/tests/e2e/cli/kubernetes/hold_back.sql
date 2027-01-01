FLUSH TABLES failover_check WITH READ LOCK;
SELECT SLEEP(@seconds);
