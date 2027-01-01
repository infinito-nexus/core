SET @sql_close := CONCAT("KILL USER '", @db_user, "';");
PREPARE stmt FROM @sql_close;
EXECUTE stmt;
DEALLOCATE PREPARE stmt;
