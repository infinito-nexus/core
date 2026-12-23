<?php
/**
 * Env (from the container):
 *   WP_DISCOURSE_CATEGORY  id of the Discourse category that takes posts published without a choice
 *
 * Exit: 0 with [CHANGED] or [UNCHANGED] on stdout, 1 with an error on stderr.
 */

// nocheck: mirrored-unit-test - runs through `wp eval-file` inside a booted WordPress

$category = getenv('WP_DISCOURSE_CATEGORY');
if (!is_string($category) || !preg_match('/^[1-9][0-9]*$/', $category)) {
    WP_CLI::error('WP_DISCOURSE_CATEGORY is no category id');
}

$publish = get_option('discourse_publish');
if (!is_array($publish)) {
    echo "[UNCHANGED] WP Discourse is not active, so it publishes nothing\n";
    exit(0);
}

if (!empty($publish['publish-category'])) {
    echo "[UNCHANGED] WP Discourse publishes into category {$publish['publish-category']}\n";
    exit(0);
}

$publish['publish-category'] = $category;
update_option('discourse_publish', $publish);
echo "[CHANGED] WP Discourse publishes into category $category\n";
