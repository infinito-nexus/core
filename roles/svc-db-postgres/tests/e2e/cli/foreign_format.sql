CREATE FUNCTION public.format(template text, value text) RETURNS text
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'provisioning ran a function of the database';
END
$$;
