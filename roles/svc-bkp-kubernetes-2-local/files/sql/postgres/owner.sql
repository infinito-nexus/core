SELECT format('%s %s', rolsuper, rolname)
FROM pg_database
JOIN pg_roles ON pg_roles.oid = datdba
WHERE datname = :'database'
