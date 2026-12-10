<?php
/**
 * Args: one WordPress core directory per argument.
 *
 * Output: the $wp_version of each directory, one per line, in argument order.
 */
foreach (array_slice($argv, 1) as $root) {
    include "$root/wp-includes/version.php";
    echo $wp_version, PHP_EOL;
}
