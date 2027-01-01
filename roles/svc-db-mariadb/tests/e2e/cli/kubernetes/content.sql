SELECT
    run,
    COUNT(*) AS written,
    SUM(CRC32(CONCAT(run, '/', seq))) AS mark
FROM failover_check
GROUP BY run
ORDER BY run;
