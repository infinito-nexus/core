SELECT format('DROP DATABASE %I WITH (FORCE)', datname)
FROM pg_database
WHERE regexp_replace(datname, '_[0-9a-f]{8}$', '') IN (
    regexp_replace(:'fresh', '_[0-9a-f]{8}$', ''),
    regexp_replace(:'replaced', '_[0-9a-f]{8}$', '')
) \gexec
SELECT format('CREATE DATABASE %I TEMPLATE template0 OWNER %I', :'fresh', :'owner') \gexec
SELECT format('REVOKE ALL ON DATABASE %I FROM PUBLIC', :'fresh') \gexec
