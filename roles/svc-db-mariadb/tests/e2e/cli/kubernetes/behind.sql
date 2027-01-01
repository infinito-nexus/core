SELECT CAST(SUBSTRING_INDEX(gtid_io_pos, '-', -1) AS SIGNED) - CAST(SUBSTRING_INDEX(@@GLOBAL.gtid_slave_pos, '-', -1) AS SIGNED)
FROM information_schema.slave_status;
