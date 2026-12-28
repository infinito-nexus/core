SELECT datname
FROM pg_database
WHERE datname <> 'template0'
ORDER BY datname;
