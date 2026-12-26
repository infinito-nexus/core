CREATE TYPE role_kind AS ENUM ('user', 'list');
CREATE TYPE account_kind AS ENUM ('user', 'api');
CREATE TYPE account_state AS ENUM ('enabled', 'disabled');
CREATE TABLE roles (
  id serial PRIMARY KEY,
  name text,
  type role_kind NOT NULL,
  permissions text[] NOT NULL
);
CREATE UNIQUE INDEX one_role_per_name ON roles (type, name);
CREATE TABLE users (
  id serial PRIMARY KEY,
  username text UNIQUE NOT NULL,
  name text NOT NULL,
  email text UNIQUE NOT NULL,
  password text,
  password_login boolean NOT NULL,
  type account_kind NOT NULL,
  status account_state NOT NULL,
  user_role_id integer NOT NULL REFERENCES roles,
  list_role_id integer REFERENCES roles
);
CREATE TABLE sessions (
  id text PRIMARY KEY,
  data jsonb NOT NULL
);
INSERT INTO roles (name, type, permissions) VALUES ('Super Admin', 'user', '{}'), ('one list', 'list', '{list:manage}');
INSERT INTO users (username, name, email, password, password_login, type, status, user_role_id)
VALUES ('administrator', 'administrator', 'administrator@example.invalid', 'hash', false, 'user', 'enabled', 1);
