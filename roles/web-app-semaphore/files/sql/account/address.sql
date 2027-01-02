BEGIN;
SET LOCAL lock_timeout = '30s';
LOCK TABLE public."user";

UPDATE public."user"
SET email = 'account-' || id || '@localhost.invalid'
WHERE email NOT LIKE '%@%'
RETURNING 'CHANGED account ' || id || ' has an address again';

SELECT NOT EXISTS (
  SELECT 1
  FROM pg_catalog.pg_constraint
  WHERE conrelid = 'public."user"'::regclass
    AND conname = 'user_email_is_address'
) AS missing
\gset
\if :missing
ALTER TABLE public."user" ADD CONSTRAINT user_email_is_address CHECK (email LIKE '%@%');
\echo CHANGED an account keeps its address
\endif
COMMIT;
