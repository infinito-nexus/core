SELECT u.status, r.name, r.permissions, l.name
FROM users AS u
JOIN roles AS r ON r.id = u.user_role_id AND r.type = 'user'
LEFT JOIN roles AS l ON l.id = u.list_role_id
WHERE u.email = :email;
