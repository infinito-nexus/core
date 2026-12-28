CREATE TABLE roles (
  id INTEGER PRIMARY KEY,
  type TEXT NOT NULL,
  name TEXT,
  permissions TEXT NOT NULL,
  UNIQUE (type, name)
);

CREATE TABLE users (
  id INTEGER PRIMARY KEY,
  username TEXT NOT NULL UNIQUE,
  password_login BOOLEAN NOT NULL,
  password TEXT,
  email TEXT NOT NULL UNIQUE,
  name TEXT NOT NULL,
  type TEXT NOT NULL,
  user_role_id INTEGER NOT NULL REFERENCES roles (id),
  list_role_id INTEGER REFERENCES roles (id),
  status TEXT NOT NULL
);

CREATE TABLE sessions (
  id TEXT PRIMARY KEY,
  data TEXT NOT NULL
);

INSERT INTO roles (id, type, name, permissions) VALUES
  (1, 'user', 'Super Admin', '{settings:manage,users:manage}'),
  (2, 'user', 'manager', '{lists:get_all}'),
  (3, 'list', 'no-access', '{}'),
  (4, 'list', 'newsletter', '{list:get,list:manage}');

INSERT INTO users (id, username, password_login, email, name, type, user_role_id, list_role_id, status) VALUES
  (1, 'administrator', false, 'administrator@example.org', 'Administrator', 'user', 1, NULL, 'enabled'),
  (2, 'member', false, 'member@example.org', 'Member', 'user', 2, 4, 'enabled'),
  (3, 'leaver', false, 'leaver@example.org', 'Leaver', 'user', 1, 4, 'enabled'),
  (4, 'disabled', false, 'disabled@example.org', 'Disabled', 'user', 2, 4, 'disabled'),
  (5, 'robot', false, 'robot@example.org', 'Robot', 'api', 2, 4, 'enabled');

INSERT INTO sessions (id, data) VALUES
  ('a', '{"user_id": 1}'),
  ('b', '{"user_id": 2}'),
  ('c', '{"user_id": 3}'),
  ('d', '{"user_id": 3}'),
  ('e', '{"user_id": 4}'),
  ('f', '{"oidc_nonce": "pending"}');
