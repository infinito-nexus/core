SET @left = CONCAT(
    '^(', LEFT(@fresh, CHAR_LENGTH(@fresh) - 9), '|', LEFT(@replaced, CHAR_LENGTH(@replaced) - 9), ')_[0-9a-f]{8}$'
);
SELECT CONCAT(
    'REVOKE ALL PRIVILEGES ON `', owned.db, '`.* FROM ', QUOTE(owned.user), '@', QUOTE(owned.host), ';'
)
FROM mysql.db AS owned
WHERE REPLACE(owned.db, '\\_', '_') REGEXP @left;
SELECT CONCAT('DROP DATABASE `', schema_name, '`;')
FROM information_schema.schemata
WHERE schema_name REGEXP @left;
