SELECT
  id,
  username,
  password,
  blocked,
  "pluginAuth",
  "pluginAuthExternalId" AS marker
FROM public."user"
WHERE username = ANY($1) OR "pluginAuthExternalId" = $2
ORDER BY id;
