SELECT format(
    'GRANT %s ON DATABASE %I TO %s',
    privilege_type,
    :'fresh',
    CASE grantee WHEN 0 THEN 'PUBLIC' ELSE quote_ident(pg_get_userbyid(grantee)) END
)
FROM pg_database, aclexplode(coalesce(datacl, acldefault('d', datdba)))
WHERE datname = :'database' \gexec
SELECT count(pg_terminate_backend(pid, 10000)) FROM pg_stat_activity WHERE datname = :'database';
BEGIN;
SELECT format('ALTER DATABASE %I RENAME TO %I', datname, :'replaced')
FROM pg_database
WHERE datname = :'database' \gexec
SELECT format('ALTER DATABASE %I RENAME TO %I', :'fresh', :'database') \gexec
COMMIT;
SELECT format('DROP DATABASE IF EXISTS %I WITH (FORCE)', :'replaced') \gexec
