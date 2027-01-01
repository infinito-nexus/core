SET @sql_alter := "ALTER USER 'root'@'localhost' IDENTIFIED VIA unix_socket AS 'mysql'";
PREPARE stmt FROM @sql_alter;
EXECUTE stmt;
DEALLOCATE PREPARE stmt;
