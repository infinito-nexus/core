<?php

/**
 * Output: CHANGED when the stored collation moved to that of the user table.
 */

use Piwik\Application\Environment;
use Piwik\Common;
use Piwik\Config;
use Piwik\Db;
use Piwik\FrontController;

define('PIWIK_INCLUDE_PATH', '/var/www/html');
define('PIWIK_USER_PATH', '/var/www/html');
define('PIWIK_ENABLE_DISPATCH', false);
define('PIWIK_ENABLE_ERROR_HANDLER', false);
define('PIWIK_ENABLE_SESSION_START', false);
require_once PIWIK_INCLUDE_PATH . '/index.php';

$environment = new Environment(null);
$environment->init();
FrontController::getInstance()->init();

$login = Db::fetchRow(
    'SELECT CHARACTER_SET_NAME AS charset, COLLATION_NAME AS collation FROM information_schema.COLUMNS'
    . ' WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME = ? AND COLUMN_NAME = ?',
    [Common::prefixTable('user'), 'login']
);
$config = Config::getInstance();
$database = $config->database;
$charset = str_replace('utf8mb3', 'utf8', strtolower($database['charset']));

if (str_replace('utf8mb3', 'utf8', $login['charset']) !== $charset) {
    file_put_contents('php://stderr', "[FAIL] Matomo is set to $charset, its user table holds {$login['charset']}\n");
    exit(1);
}
if (($database['collation'] ?? '') !== $login['collation']) {
    $database['collation'] = $login['collation'];
    $config->database = $database;
    $config->forceSave();
    echo "CHANGED\n";
}
