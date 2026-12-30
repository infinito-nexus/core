INSERT INTO crossposter.cursors (route, source, cursor)
VALUES (%(route)s, %(source)s, %(cursor)s)
ON CONFLICT (route) DO UPDATE
    SET source = excluded.source, cursor = excluded.cursor, updated_at = now();
