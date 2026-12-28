UPDATE users
SET email = %(new)s
WHERE email = %(old)s;
