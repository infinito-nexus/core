CREATE TEMP TABLE rbac_roles AS
SELECT r.value->>'name' AS name,
       '{' || (SELECT group_concat(p.value) FROM json_each(r.value, '$.permissions') AS p) || '}' AS permissions,
       r.key + 1 AS rank
FROM json_each(:roles) AS r;
