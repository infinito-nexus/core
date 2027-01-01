SET SESSION group_concat_max_len = 1073741824;
SELECT 'DO GET_LOCK(@replaced, @patience);';
SELECT 'SET SESSION lock_wait_timeout = @patience;';
SELECT CONCAT('CREATE DATABASE `', @replaced, '`;');
SELECT CONCAT('KILL USER ', QUOTE(owned.user), ';')
FROM mysql.db AS owned
WHERE REPLACE(REPLACE(owned.db, '\\_', '_'), '\\%', '%') = @database;
SELECT CONCAT('DROP TRIGGER `', trigger_schema, '`.`', REPLACE(trigger_name, '`', '``'), '`;')
FROM information_schema.triggers
WHERE trigger_schema IN (@database, @fresh);
SELECT CONCAT('DROP VIEW `', table_schema, '`.`', REPLACE(table_name, '`', '``'), '`;')
FROM information_schema.views
WHERE table_schema = @database;
SELECT CONCAT(
    'RENAME TABLE ',
    GROUP_CONCAT(
        '`', table_schema, '`.`', REPLACE(table_name, '`', '``'), '` TO `',
        IF(table_schema = @fresh, @database, @replaced), '`.`', REPLACE(table_name, '`', '``'), '`'
        ORDER BY table_schema = @fresh, table_name
        SEPARATOR ', '
    ),
    ';'
)
FROM information_schema.tables
WHERE table_schema IN (@database, @fresh) AND table_type <> 'VIEW'
HAVING COUNT(*) > 0;
SELECT CONCAT('DROP ', routine_type, ' IF EXISTS `', routine_schema, '`.`', REPLACE(routine_name, '`', '``'), '`;')
FROM information_schema.routines
WHERE routine_schema = @database;
SELECT CONCAT('DROP EVENT `', event_schema, '`.`', REPLACE(event_name, '`', '``'), '`;')
FROM information_schema.events
WHERE event_schema = @database;
