SELECT table_name
FROM information_schema.views
WHERE table_schema = @place
ORDER BY table_name;
