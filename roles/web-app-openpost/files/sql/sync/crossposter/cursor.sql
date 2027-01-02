SELECT cursor
FROM crossposter.cursors
WHERE route = $1 AND source = $2;
