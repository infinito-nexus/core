SELECT coalesce(json_agg(item ORDER BY item.id), '[]'::json)
FROM crossposter.items AS item
WHERE item.source_url = :'source_url';
