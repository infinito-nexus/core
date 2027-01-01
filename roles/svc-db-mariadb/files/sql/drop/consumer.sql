SET @sql_drop := CONCAT('DROP USER IF EXISTS ', QUOTE(@db_user), '@', QUOTE('%'));
PREPARE stmt FROM @sql_drop;
EXECUTE stmt;
DEALLOCATE PREPARE stmt;

SET @sql_drop := CONCAT('DROP DATABASE IF EXISTS `', REPLACE(@db_name, '`', '``'), '`');
PREPARE stmt FROM @sql_drop;
EXECUTE stmt;
DEALLOCATE PREPARE stmt;
