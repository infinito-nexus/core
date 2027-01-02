#!/usr/bin/env php
<?php
/**
 * Environment:
 *   STUB_DATABASE: JSON file with the domain of the "network", its "sites", a "text" and the "guid" of a post.
 *   STUB_REFUSES: text whose replacement fails, empty for none.
 *   STUB_WARNS: what the database answers when wp only warns about that failure, empty when wp ends with it.
 *   INFINITO_NETWORK_BASE_URLS: addresses of every site for the drop-in of the role, which a command on the network loads.
 */

const PREFIX = 'wp_';
const TABLES = array(
    PREFIX . 'blogs' => array('sites'),
    PREFIX . 'posts' => array('guid', 'text'),
    PREFIX . 'site' => array('network'),
);

$words = array();
$options = array();
foreach (array_slice($argv, 1) as $word) {
    if (str_starts_with($word, '--')) {
        list($name, $value) = explode('=', substr($word, 2), 2) + array(1 => '');
        $options[$name] = $value;
    } else {
        $words[] = $word;
    }
}
$file = (string) getenv('STUB_DATABASE');
$database = json_decode((string) file_get_contents($file), true, 512, JSON_THROW_ON_ERROR);
$filters = array();

function add_filter(string $hook, callable $callback): void
{
    $GLOBALS['filters'][$hook] = $callback;
}

function is_multisite(): bool
{
    return true;
}

function is_subdomain_install(): bool
{
    return true;
}

function get_site_by_path(string $domain, string $path, ?int $segments = null): mixed
{
    $filter = $GLOBALS['filters']['pre_get_site_by_path'] ?? static fn (): mixed => null;
    return $filter(null, $domain, $path, $segments) ?? in_array($domain, $GLOBALS['database']['sites'], true);
}

$fail = static function (string $reason): never {
    fwrite(STDERR, "Error: {$reason}\n");
    exit(1);
};

if ($words[0] === 'eval-file') {
    echo $database['network'];
    exit(0);
}
if ($words === array('config', 'get', 'table_prefix')) {
    echo PREFIX, "\n";
    exit(0);
}

define('ABSPATH', '/');
$_SERVER['HTTP_HOST'] = $options['url'] ?? '';
require dirname(__DIR__, 5) . '/files/mu-plugins/infinito-network-origins.php';
if (!get_site_by_path($_SERVER['HTTP_HOST'], '/')) {
    $fail("Site '{$_SERVER['HTTP_HOST']}' not found.");
}
if (array_slice($words, 0, 2) === array('site', 'list')) {
    echo implode("\n", $database['sites']), "\n";
    exit(0);
}
if ($words[0] !== 'search-replace') {
    $fail("{$words[0]} is unknown here");
}

list(, $search, $replacement) = $words;
$replace = static fn (string $held): string => isset($options['regex'])
    ? (string) preg_replace(chr(1) . $search . chr(1) . ($options['regex-flags'] ?? ''), $replacement, $held)
    : str_replace($search, $replacement, $held);
$tables = array_slice($words, 3) ?: array_keys(TABLES);
$skippedTables = explode(',', $options['skip-tables'] ?? '');
if (!isset($options['network'])) {
    array_push($skippedTables, PREFIX . 'blogs', PREFIX . 'site');
}
$refuses = (string) getenv('STUB_REFUSES');
foreach (array_diff(array_intersect(array_keys(TABLES), $tables), $skippedTables) as $table) {
    foreach (array_diff(TABLES[$table], explode(',', $options['skip-columns'] ?? '')) as $column) {
        foreach ((array) $database[$column] as $held) {
            if ($refuses !== '' && str_contains($held, $refuses) && !str_contains($replace($held), $refuses)) {
                if ((string) getenv('STUB_WARNS') !== '') {
                    fwrite(STDERR, "Warning: Error updating column '{$column}' in table '{$table}': " . getenv('STUB_WARNS') . "\n");
                    continue 2;
                }
                $fail("{$table} is gone");
            }
        }
        $database[$column] = is_array($database[$column])
            ? array_map($replace, $database[$column])
            : $replace($database[$column]);
        file_put_contents($file, json_encode($database, JSON_THROW_ON_ERROR | JSON_UNESCAPED_SLASHES));
    }
}
