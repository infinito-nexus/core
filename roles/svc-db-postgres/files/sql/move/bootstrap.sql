SELECT unnest(ARRAY[rolname::text, format('CREATE ROLE %I;', rolname)])
FROM pg_authid
WHERE oid = 10;
