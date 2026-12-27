SELECT format(
    'SELECT %L, %L, count(*) FROM ONLY %I.%I',
    current_database(), format('%I.%I', space.nspname, relation.relname), space.nspname, relation.relname
)
FROM pg_class AS relation
INNER JOIN pg_namespace AS space ON relation.relnamespace = space.oid
WHERE
    relation.relkind = 'r'
    AND space.nspname <> 'information_schema'
    AND space.nspname !~ '^pg_'
    AND NOT EXISTS (
        SELECT 1
        FROM pg_depend AS member
        WHERE
            member.classid = 'pg_class'::regclass
            AND member.objid = relation.oid
            AND member.deptype = 'e'
    )
ORDER BY space.nspname, relation.relname \gexec
