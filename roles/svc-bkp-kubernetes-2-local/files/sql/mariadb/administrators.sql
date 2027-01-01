SELECT COALESCE(JSON_ARRAYAGG(DISTINCT REPLACE(REPLACE(owned.db, '\\_', '_'), '\\%', '%')), '[]')
FROM mysql.db AS owned
WHERE
    EXISTS (
        SELECT 1
        FROM information_schema.user_privileges AS may
        WHERE
            may.privilege_type <> 'USAGE'
            AND may.grantee = CONCAT('''', owned.user, '''@''', owned.host, '''')
    )
    OR EXISTS (
        SELECT 1
        FROM mysql.roles_mapping AS part
        WHERE part.user = owned.user AND part.host = owned.host
    )
