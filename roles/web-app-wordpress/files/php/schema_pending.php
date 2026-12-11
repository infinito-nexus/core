<?php
/**
 * Output: one line per schema statement dbDelta() would still run against the
 * database of every site, empty when the schema matches the core.
 */
require_once ABSPATH . 'wp-admin/includes/upgrade.php';

$pending = array_values(dbDelta(wp_get_db_schema('all'), false));
if (is_multisite()) {
    foreach (get_sites(['fields' => 'ids', 'number' => 0, 'spam' => 0, 'deleted' => 0, 'archived' => 0]) as $site) {
        switch_to_blog($site);
        $pending = array_merge($pending, array_values(dbDelta(wp_get_db_schema('blog', $site), false)));
        restore_current_blog();
    }
}
foreach ($pending as $statement) {
    echo $statement, PHP_EOL;
}
