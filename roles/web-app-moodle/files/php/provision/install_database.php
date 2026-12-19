<?php
// nocheck: mirrored-unit-test - hands its options to Moodle's own admin/cli/install_database.php,
// which needs config.php and an empty database; nothing loads without the Moodle tree of the image
/**
 * Required env, supplied by the calling task via `container exec -e KEY`:
 *   MOODLE_CLI_DIR         directory holding Moodle's admin/cli scripts
 *   MOODLE_ADMIN_USERNAME  username of the site administrator
 *   MOODLE_ADMIN_PASSWORD  password of the site administrator
 *   MOODLE_ADMIN_EMAIL     email of the site administrator
 *   MOODLE_SITE_FULLNAME   full name of the site
 *   MOODLE_SITE_SHORTNAME  short name of the site
 */

$installer = getenv('MOODLE_CLI_DIR') . '/install_database.php';

$_SERVER['argv'] = [
    $installer,
    '--agree-license',
    '--adminuser=' . getenv('MOODLE_ADMIN_USERNAME'),
    '--adminpass=' . getenv('MOODLE_ADMIN_PASSWORD'),
    '--adminemail=' . getenv('MOODLE_ADMIN_EMAIL'),
    '--fullname=' . getenv('MOODLE_SITE_FULLNAME'),
    '--shortname=' . getenv('MOODLE_SITE_SHORTNAME'),
];
$_SERVER['argc'] = count($_SERVER['argv']);

require $installer;
