SELECT coalesce(json_agg(datname ORDER BY datname), '[]')
FROM pg_database
JOIN pg_roles ON pg_roles.oid = datdba
WHERE rolsuper
