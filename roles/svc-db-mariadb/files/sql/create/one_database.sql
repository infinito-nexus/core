SET @db_name := REPLACE(REPLACE(@db_name, '_', '\\_'), '%', '\\%');
