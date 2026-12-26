\getenv members RBAC_MEMBERS
\getenv role_ids PEERTUBE_RBAC_ROLE_IDS
\getenv plugin PEERTUBE_OIDC_PLUGIN
UPDATE public."user" AS account
SET email = member.email
FROM (
  SELECT DISTINCT ON (lower(entry->>'email')) entry->>'username' AS username, entry->>'email' AS email
  FROM jsonb_each(:'members'::jsonb) AS grp
  CROSS JOIN jsonb_array_elements(grp.value) AS entry
  WHERE COALESCE(entry->>'email', '') <> ''
  ORDER BY lower(entry->>'email'), entry->>'username'
) AS member
WHERE account.username = member.username
  AND account."pluginAuth" = :'plugin'
  AND account."pluginAuthExternalId" IS NULL
  AND account."lastLoginDate" IS NULL
  AND NOT EXISTS (
    SELECT 1 FROM public."user" AS holder WHERE lower(holder.email) = lower(member.email)
  )
RETURNING 'CHANGED ' || account.username || ' email';
WITH member AS (
  SELECT lower(entry->>'email') AS email,
         entry->>'username' AS username,
         (:'role_ids'::jsonb->>grp.key)::integer AS role
  FROM jsonb_each(:'members'::jsonb) AS grp
  CROSS JOIN jsonb_array_elements(grp.value) AS entry
  WHERE COALESCE(entry->>'email', '') <> ''
),
desired AS (
  SELECT account.id,
         COALESCE(
           (
             SELECT min(member.role)
             FROM member
             WHERE member.email = lower(account.email)
                OR member.username = account.username
           ),
           (:'role_ids'::jsonb->>'user')::integer
         ) AS role
  FROM public."user" AS account
  WHERE account."pluginAuth" = :'plugin'
),
revoked AS (
  DELETE FROM public."oAuthToken" AS token
  USING public."user" AS account
  WHERE token."userId" = account.id
    AND account."pluginAuth" = :'plugin'
    AND token."authName" IS NULL
  RETURNING account.username
),
updated AS (
  UPDATE public."user" AS account
  SET role = desired.role
  FROM desired
  WHERE account.id = desired.id
    AND account.role IS DISTINCT FROM desired.role
  RETURNING account.username, account.role
)
SELECT 'CHANGED ' || username || ' role=' || role FROM updated
UNION ALL
SELECT DISTINCT 'CHANGED ' || username || ' password tokens revoked' FROM revoked
UNION ALL
SELECT 'UNCHANGED'
WHERE NOT EXISTS (SELECT 1 FROM updated) AND NOT EXISTS (SELECT 1 FROM revoked);
UPDATE public."user" AS account
SET "noWelcomeModal" = true
WHERE account."pluginAuth" = :'plugin'
  AND account.role = (:'role_ids'::jsonb->>'administrator')::integer
  AND account."noWelcomeModal" IS NOT TRUE
RETURNING 'CHANGED ' || account.username || ' setup wizard dismissed';
