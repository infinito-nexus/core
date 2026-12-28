INSERT INTO users (email, password_hash, is_admin)
VALUES (%(email)s, %(password_hash)s, %(is_admin)s);
