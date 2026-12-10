<?php
/**
 * Args: one WordPress core directory per argument.
 *
 * Output: the $wp_version of each directory, one per line, in argument order;
 * 0 for a directory whose version.php is missing, empty, unparsable or holds
 * no version.
 */
foreach (array_slice($argv, 1) as $root) {
    $wp_version = null;
    try {
        @include "$root/wp-includes/version.php";
    } catch (ParseError $error) {
        $wp_version = null;
    }
    $valid = is_string($wp_version) && preg_match('/^\d+(\.\d+)+/', $wp_version) === 1;
    echo $valid ? $wp_version : '0', PHP_EOL;
}
