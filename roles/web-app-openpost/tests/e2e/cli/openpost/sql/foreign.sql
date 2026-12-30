SELECT coalesce(json_agg(relation.oid::regclass), '[]'::json)
FROM pg_class AS relation
INNER JOIN pg_namespace AS namespace ON relation.relnamespace = namespace.oid
WHERE
    relation.relkind IN ('r', 'p', 'v', 'm')
    AND namespace.nspname NOT IN ('crossposter', 'information_schema')
    AND namespace.nspname NOT LIKE 'pg\_%'
    AND has_table_privilege(
        :'account', relation.oid, 'SELECT, INSERT, UPDATE, DELETE'
    );
