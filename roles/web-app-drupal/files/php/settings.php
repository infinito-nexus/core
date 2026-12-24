<?php

declare(strict_types=1);

use Drupal\Core\Installer\InstallerKernel;
use Symfony\Component\HttpFoundation\Request;

$read = static fn (string $name): array => json_decode((string) getenv($name), true, flags: JSON_THROW_ON_ERROR);
$root = dirname($app_root);
$config = $read('DRUPAL_CONFIG');
$state = hash('xxh128', file_get_contents("{$root}/build-id") . getenv('DRUPAL_CONFIG'));

$databases['default']['default'] = $read('DRUPAL_DATABASE') + [
    'driver' => 'mysql',
    'init_commands' => ['isolation_level' => 'SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED'],
];

$settings = array_replace($settings, $read('DRUPAL_SETTINGS'), [
    'config_sync_directory' => "{$root}/config",
    'deployment_identifier' => $state,
    'file_private_path' => "{$root}/private",
    'php_storage' => ['default' => ['directory' => "{$root}/cache"]],
    'reverse_proxy' => true,
    'reverse_proxy_trusted_headers' => Request::HEADER_X_FORWARDED_FOR
        | Request::HEADER_X_FORWARDED_HOST
        | Request::HEADER_X_FORWARDED_PORT
        | Request::HEADER_X_FORWARDED_PROTO,
    'skip_permissions_hardening' => true,
]);

$redis = $read('DRUPAL_REDIS');
if ($redis === []) {
    $settings['cache']['default'] = 'cache.backend.memory.memory';
} elseif (!InstallerKernel::installationAttempted()) {
    $settings['cache']['default'] = 'cache.backend.redis';
    $settings['cache_prefix'] = "{$redis['prefix']}:{$state}:";
    $settings['container_yamls'][] = 'modules/contrib/redis/example.services.yml';
    $settings['container_yamls'][] = 'modules/contrib/redis/redis.services.yml';
    $settings['redis.connection'] = $redis['connection'] + ['interface' => 'PhpRedis'];
    $settings['redis_perm_ttl_dynamic_page_cache'] = '7 days';
    $settings['redis_perm_ttl_page'] = '7 days';
    $settings['redis_perm_ttl_render'] = '7 days';
    $class_loader->addPsr4('Drupal\\redis\\', 'modules/contrib/redis/src');
}
