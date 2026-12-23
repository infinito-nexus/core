<?php
// nocheck: mirrored-unit-test - reads one row of a live Moodle database; the shell that consumes
// its output is covered by roles/web-app-moodle/tests/integration/python/files/build/moodle/test_transit.py
/**
 * Prints the $release the site's database records, or nothing while it holds no Moodle site.
 *
 * Required env, the one config.php reads:
 *   MOODLE_DB_TYPE    mariadb, mysqli or pgsql
 *   MOODLE_DB_HOST    database host
 *   MOODLE_DB_PORT    database port
 *   MOODLE_DB_NAME    database name
 *   MOODLE_DB_USER    database user
 *   MOODLE_DB_PASS    database password
 *   MOODLE_DB_PREFIX  table prefix
 */

const MOODLE_PDO_DRIVERS = ['mariadb' => 'mysql', 'mysqli' => 'mysql', 'pgsql' => 'pgsql'];
const MOODLE_MISSING_TABLE_STATES = ['42S02', '42P01'];

$driver = MOODLE_PDO_DRIVERS[getenv('MOODLE_DB_TYPE')] ?? null;
if ($driver === null) {
    fwrite(STDERR, 'MOODLE_DB_TYPE names no database this reader supports' . PHP_EOL);
    exit(1);
}

$pdo = new PDO(
    sprintf('%s:host=%s;port=%s;dbname=%s', $driver, getenv('MOODLE_DB_HOST'), getenv('MOODLE_DB_PORT'), getenv('MOODLE_DB_NAME')),
    getenv('MOODLE_DB_USER'),
    getenv('MOODLE_DB_PASS'),
    [PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION]
);

try {
    $statement = $pdo->prepare('SELECT value FROM ' . getenv('MOODLE_DB_PREFIX') . 'config WHERE name = ?');
    $statement->execute(['release']);
} catch (PDOException $error) {
    if (in_array($error->getCode(), MOODLE_MISSING_TABLE_STATES, true)) {
        exit(0);
    }
    throw $error;
}

$release = $statement->fetchColumn();
if ($release !== false) {
    echo $release, PHP_EOL;
}
