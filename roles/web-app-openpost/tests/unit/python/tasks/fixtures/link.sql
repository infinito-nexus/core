INSERT INTO user_identities (user_id)
SELECT id FROM users
WHERE email = %(email)s;
