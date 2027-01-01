CREATE TABLE sign_in AS
SELECT CURRENT_USER() AS login, CAST(@@global.read_only AS CHAR) IN ('0', 'OFF') AS is_writer;
SELECT CONCAT_WS('|', login, is_writer) FROM sign_in;
