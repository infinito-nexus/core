SELECT COALESCE(JSON_ARRAYAGG(made.name ORDER BY made.name), '[]')
FROM (
    SELECT
        table_name AS name,
        definer
    FROM information_schema.views
    WHERE table_schema = DATABASE()
    UNION ALL
    SELECT
        routine_name AS name,
        definer
    FROM information_schema.routines
    WHERE routine_schema = DATABASE()
    UNION ALL
    SELECT
        trigger_name AS name,
        definer
    FROM information_schema.triggers
    WHERE trigger_schema = DATABASE()
    UNION ALL
    SELECT
        event_name AS name,
        definer
    FROM information_schema.events
    WHERE event_schema = DATABASE()
) AS made
WHERE
    made.definer NOT IN (
        SELECT CONCAT(owned.user, '@', owned.host)
        FROM mysql.db AS owned
        WHERE REPLACE(REPLACE(owned.db, '\\_', '_'), '\\%', '%') = DATABASE()
    )
