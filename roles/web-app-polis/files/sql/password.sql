\getenv role POSTGRES_USER
\getenv password POSTGRES_PASSWORD
SELECT format('ALTER ROLE %I PASSWORD %L', :'role', :'password') \gexec
