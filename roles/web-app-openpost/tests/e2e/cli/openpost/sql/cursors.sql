SELECT coalesce(json_object_agg(route, cursor), '{}'::json)
FROM crossposter.cursors;
