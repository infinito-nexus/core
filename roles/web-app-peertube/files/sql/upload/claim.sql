UPDATE public."user"
SET
  "pluginAuthExternalId" = $2,
  "lastLoginDate" = COALESCE("lastLoginDate", now())
WHERE id = $1 AND "pluginAuth" IS NULL
RETURNING id;
