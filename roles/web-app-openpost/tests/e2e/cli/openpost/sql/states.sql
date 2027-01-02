SELECT coalesce(json_agg(DISTINCT state), '[]'::json)
FROM crossposter.items;
