<?php
// nocheck: mirrored-unit-test - runs the migrations of an app through Nextcloud's MigrationService,
// which only exists once the server has booted inside the container
// Params: $argv[1] the Nextcloud server root; $argv[2] the app id.
// Output: "MIGRATED <json list>" with the versions this run executed, an empty list when
// oc_migrations already records every migration the app folder holds.

define("OC_CONSOLE", 1);

[, $serverRoot, $appId] = $argv;

require_once $serverRoot . "/lib/base.php";

$migrations = new \OC\DB\MigrationService($appId, \OCP\Server::get(\OC\DB\Connection::class));
$before = $migrations->getMigratedVersions();
$migrations->migrate();

echo "MIGRATED " . json_encode(array_values(array_diff($migrations->getMigratedVersions(), $before))) . "\n";
