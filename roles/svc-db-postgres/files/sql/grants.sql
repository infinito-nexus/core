WITH owned AS (
    SELECT
        'SCHEMA' AS kind,
        'to_regnamespace' AS finder,
        format('%I', space.nspname) AS name,
        space.nspowner AS owner,
        space.nspacl AS acl
    FROM pg_namespace AS space
    UNION ALL
    SELECT
        CASE relation.relkind WHEN 'S' THEN 'SEQUENCE' ELSE 'TABLE' END AS kind,
        'to_regclass' AS finder,
        format('%I.%I', space.nspname, relation.relname) AS name,
        relation.relowner AS owner,
        relation.relacl AS acl
    FROM pg_class AS relation
    INNER JOIN pg_namespace AS space ON relation.relnamespace = space.oid
    WHERE relation.relkind IN ('r', 'p', 'v', 'm', 'f', 'S')
),

held AS (
    SELECT
        owned.kind,
        owned.finder,
        owned.name,
        account.rolname,
        entry.is_grantable,
        string_agg(entry.privilege_type, ', ' ORDER BY entry.privilege_type)
            AS privileges
    FROM owned
    INNER JOIN pg_roles AS login ON owned.owner = login.oid
    CROSS JOIN LATERAL aclexplode(owned.acl) AS entry
    INNER JOIN pg_roles AS account ON entry.grantee = account.oid
    WHERE login.rolname = current_user AND entry.grantee <> owned.owner
    GROUP BY
        owned.kind, owned.finder, owned.name, account.rolname, entry.is_grantable
)

SELECT
    format(
        'SELECT %L WHERE %s(%L) IS NOT NULL \gexec',
        format(
            'GRANT %s ON %s %s TO %I%s',
            held.privileges,
            held.kind,
            held.name,
            held.rolname,
            CASE WHEN held.is_grantable THEN ' WITH GRANT OPTION' ELSE '' END
        ),
        held.finder,
        held.name
    ) AS statement
FROM held
ORDER BY held.kind, held.name, held.rolname;
