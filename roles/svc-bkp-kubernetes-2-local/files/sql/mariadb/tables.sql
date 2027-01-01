SELECT GET_LOCK(@replaced, 2 * @patience);
SELECT CONCAT(
    COALESCE(SUM(table_schema = @fresh), 0), ' new, ', COALESCE(SUM(table_schema = @replaced), 0), ' old'
)
FROM information_schema.tables
WHERE table_schema IN (@fresh, @replaced) AND table_type <> 'VIEW';
