<?php
/**
 * Args: one WordPress core directory per argument.
 *
 * Output: the $wp_version of each directory, one per line, in argument order;
 * 0 for a directory whose version.php is missing, empty, cut short or holds
 * no version.
 */
foreach (array_slice($argv, 1) as $root) {
    $source = @file_get_contents("$root/wp-includes/version.php");
    $found = is_string($source)
        && preg_match('/^\$wp_version\s*=\s*\'(\d+(?:\.\d+)+[^\']*)\';/m', $source, $match) === 1;
    echo $found ? $match[1] : '0', PHP_EOL;
}
