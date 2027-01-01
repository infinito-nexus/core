SELECT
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
    ) AS is_administrator,
    CONCAT(
        'SET SESSION AUTHORIZATION ', QUOTE(owned.user), '@', QUOTE(owned.host), '; USE `', @place, '`;'
    ) AS turn
FROM mysql.db AS owned
WHERE REPLACE(REPLACE(owned.db, '\\_', '_'), '\\%', '%') = @database;
