CREATE TEMP TABLE rbac_wanted AS
SELECT lower(w.username) AS username,
       lower(w.email) AS email,
       CASE WHEN w.role_name = :admin_role
            THEN CAST(:admin_role_id AS INTEGER)
            ELSE (SELECT r.id FROM roles AS r WHERE r.name = w.role_name AND r.type = 'user')
       END AS role_id,
       min(w.rank) AS rank
FROM (
  SELECT :administrator->>'username' AS username,
         :administrator->>'email' AS email,
         :admin_role AS role_name,
         0 AS rank
  UNION ALL
  SELECT entry.value->>'username',
         entry.value->>'email',
         grp.key,
         CASE WHEN grp.key = :admin_role
              THEN 0
              ELSE (SELECT rbac_roles.rank FROM rbac_roles WHERE rbac_roles.name = grp.key)
         END
  FROM json_each(:members) AS grp
  CROSS JOIN json_each(grp.value) AS entry
) AS w
GROUP BY lower(w.email);
