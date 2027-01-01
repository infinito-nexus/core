SELECT CONCAT(
    'CREATE DATABASE `', @fresh, '` CHARACTER SET ', default_character_set_name,
    ' COLLATE ', default_collation_name, ';'
)
FROM information_schema.schemata
WHERE schema_name = @database;
SELECT CONCAT(
    'GRANT ALL PRIVILEGES ON `', REPLACE(@fresh, '_', '\\_'), '`.* TO ',
    QUOTE(owned.user), '@', QUOTE(owned.host), ';'
)
FROM mysql.db AS owned
WHERE REPLACE(REPLACE(owned.db, '\\_', '_'), '\\%', '%') = @database;
