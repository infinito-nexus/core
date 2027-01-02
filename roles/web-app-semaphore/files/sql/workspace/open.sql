SELECT name
FROM public.runner
WHERE project_id IS NOT NULL
  AND name ~ '^ws-[0-9a-f]{8}-([0-9a-f]{4}-){3}[0-9a-f]{12}$'
ORDER BY name;
