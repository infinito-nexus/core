<?php
/**
 * Output:
 *   The main domain the database holds for the network, nothing when the installation has no network yet.
 */

$setting = static fn (string $name): string => trim((string) WP_CLI::runcommand("config get {$name}", array('return' => true)));
list($host, $port) = explode(':', $setting('DB_HOST'), 2) + array(1 => '3306');
$database = new mysqli($host, $setting('DB_USER'), $setting('DB_PASSWORD'), $setting('DB_NAME'), (int) $port);
$table = $database->real_escape_string($setting('table_prefix') . 'site');
if ($database->query("SHOW TABLES LIKE '{$table}'")->num_rows > 0) {
    $network = $database->query("SELECT domain FROM `{$table}` WHERE id = 1")->fetch_row();
    echo $network[0] ?? '';
}
