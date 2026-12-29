SELECT
    pg_encoding_to_char(template.encoding),
    template.datcollate,
    template.datctype,
    coalesce(to_jsonb(template) ->> 'datlocprovider', 'c'),
    coalesce(to_jsonb(template) ->> 'datlocale', to_jsonb(template) ->> 'daticulocale', '')
FROM pg_database AS template
WHERE template.datname = 'template0';
