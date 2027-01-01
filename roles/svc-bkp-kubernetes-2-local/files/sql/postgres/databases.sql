SELECT coalesce(json_agg(datname ORDER BY datname), '[]')
FROM pg_database
WHERE datname NOT IN ('template0', 'template1')
