SELECT coalesce(json_object_agg(extname, nspname), '{}')
FROM pg_extension
JOIN pg_namespace ON pg_namespace.oid = extnamespace
WHERE extname <> 'plpgsql'
