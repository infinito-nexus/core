SELECT count(*)
FROM sessions AS s
JOIN users AS u ON u.id = s.data->>'user_id'
WHERE u.email = :email;
