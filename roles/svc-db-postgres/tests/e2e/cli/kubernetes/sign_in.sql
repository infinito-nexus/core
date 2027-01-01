CREATE TABLE sign_in AS SELECT current_user AS login, pg_is_in_recovery() AS is_replica;
SELECT login, is_replica FROM sign_in;
