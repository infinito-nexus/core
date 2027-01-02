SELECT format('CREATE ROLE %I', %(username)s)
WHERE
    NOT EXISTS (
        SELECT 1 FROM pg_roles
        WHERE rolname = %(username)s
    ) \gexec

SELECT format('ALTER ROLE %I WITH LOGIN PASSWORD %L', %(username)s, %(password)s) \gexec

SELECT format('GRANT USAGE ON SCHEMA crossposter TO %I', %(username)s) \gexec

SELECT
    format(
        'GRANT SELECT, INSERT, UPDATE ON ALL TABLES IN SCHEMA crossposter TO %I',
        %(username)s
    ) \gexec

SELECT
    format(
        'GRANT USAGE ON ALL SEQUENCES IN SCHEMA crossposter TO %I',
        %(username)s
    ) \gexec
