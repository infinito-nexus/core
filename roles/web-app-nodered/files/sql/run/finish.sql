UPDATE sync.run SET finished_at = $2, changes = $3, errors = $4, message = $5 WHERE id = $1;
