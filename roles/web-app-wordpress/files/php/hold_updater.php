<?php
/**
 * Exit: 0 with [CHANGED] or [UNCHANGED] on stdout, 1 with [FAIL] on stderr while an update holds the lock.
 */
if (defined('WP_AUTO_UPDATE_CORE') && WP_AUTO_UPDATE_CORE === false) {
    echo "[UNCHANGED] WordPress does not update its core in the background\n";
    exit(0);
}

require_once ABSPATH . 'wp-admin/includes/class-wp-upgrader.php';

if (!WP_Upgrader::create_lock('auto_updater')) {
    file_put_contents('php://stderr', "[FAIL] a background update of WordPress is running\n");
    exit(1);
}

echo "[CHANGED] the background updater of WordPress is locked\n";
