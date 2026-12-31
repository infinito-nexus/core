SELECT
    migration.job_class_name,
    migration.table_name,
    CASE migration.status
        WHEN 0 THEN 'paused'
        WHEN 1 THEN 'active'
        WHEN 4 THEN 'failed'
        WHEN 5 THEN 'finalizing'
        ELSE 'unknown'
    END AS state
FROM batched_background_migrations AS migration
WHERE migration.status NOT IN (3, 6)
ORDER BY migration.id;
