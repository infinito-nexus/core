<?php

declare(strict_types=1);

namespace Infinito\Drupal;

use DateInterval;
use DateTimeImmutable;
use Drupal\Core\Installer\InstallerKernel;
use JsonException;
use PHPUnit\Framework\Attributes\RunTestsInSeparateProcesses;
use PHPUnit\Framework\TestCase;

#[RunTestsInSeparateProcesses]
final class SettingsTest extends TestCase
{
    private const ENVIRONMENT = [
        'DRUPAL_CONFIG' => ['system.site' => ['name' => 'Site']],
        'DRUPAL_DATABASE' => ['database' => 'cms', 'host' => 'db', 'password' => 'p', 'port' => '3306', 'username' => 'u'],
        'DRUPAL_REDIS' => ['connection' => ['host' => 'cache'], 'prefix' => 'cms'],
        'DRUPAL_SETTINGS' => ['hash_salt' => 'salt', 'reverse_proxy_addresses' => ['192.0.2.1']],
    ];

    private string $root;

    protected function setUp(): void
    {
        require_once __DIR__ . '/drupal_stubs.php';
        require_once __DIR__ . '/symfony_stubs.php';
        $this->root = sys_get_temp_dir() . '/' . uniqid('settings', true);
        mkdir($this->root);
        $this->build('first');
        foreach (self::ENVIRONMENT as $name => $value) {
            putenv("{$name}=" . json_encode($value));
        }
    }

    protected function tearDown(): void
    {
        unlink("{$this->root}/build-id");
        rmdir($this->root);
    }

    private function build(string $id): void
    {
        file_put_contents("{$this->root}/build-id", $id);
    }

    private function load(): array
    {
        $app_root = "{$this->root}/web";
        $settings = [];
        $databases = [];
        $config = [];
        $class_loader = new class () {
            public array $paths = [];

            public function addPsr4(string $prefix, string $path): void
            {
                $this->paths[$prefix] = $path;
            }
        };
        require dirname(__DIR__, 4) . '/files/php/settings.php';

        return [$settings, $class_loader->paths];
    }

    public function testACacheIsSharedOnlyByTheSameCodeAndConfiguration(): void
    {
        [$first] = $this->load();
        [$again] = $this->load();
        $this->build('second');
        [$code] = $this->load();
        $this->build('first');
        putenv('DRUPAL_CONFIG={"system.site":{"name":"Other"}}');
        [$configuration] = $this->load();

        self::assertSame($first['cache_prefix'], $again['cache_prefix']);
        self::assertCount(3, array_unique(array_column([$first, $code, $configuration], 'cache_prefix')));
        self::assertCount(3, array_unique(array_column([$first, $code, $configuration], 'deployment_identifier')));
    }

    public function testACachedPageLeavesTheSharedCacheWithinDays(): void
    {
        [$settings] = $this->load();
        $now = new DateTimeImmutable();

        foreach (['page', 'dynamic_page_cache', 'render'] as $bin) {
            $lifetime = DateInterval::createFromDateString($settings["redis_perm_ttl_{$bin}"]);
            self::assertGreaterThan($now, $now->add($lifetime));
            self::assertLessThan($now->modify('+30 days'), $now->add($lifetime));
        }
    }

    public function testTheInstallerAndAnUpdateRunWithoutTheSharedCache(): void
    {
        InstallerKernel::$installing = true;
        [$installing, $installerPaths] = $this->load();
        InstallerKernel::$installing = false;
        putenv('DRUPAL_REDIS={}');
        [$updating, $updatePaths] = $this->load();

        self::assertArrayNotHasKey('cache', $installing);
        self::assertArrayNotHasKey('cache_prefix', $updating);
        self::assertNotContains(
            $updating['cache']['default'] ?? 'cache.backend.database',
            ['cache.backend.database', 'cache.backend.redis'],
            'the next update would read what this one cached',
        );
        self::assertSame([[], []], [$installerPaths, $updatePaths]);
    }

    public function testTheProxyMayNotSetThePathPrefix(): void
    {
        [$settings] = $this->load();

        self::assertSame(0, $settings['reverse_proxy_trusted_headers'] & 32);
        self::assertSame(['192.0.2.1'], $settings['reverse_proxy_addresses']);
    }

    public function testAMissingVariableStopsTheSite(): void
    {
        foreach (array_keys(self::ENVIRONMENT) as $name) {
            putenv($name);
            try {
                $this->load();
                self::fail("the site started without {$name}");
            } catch (JsonException) {
                putenv("{$name}=" . json_encode(self::ENVIRONMENT[$name]));
            }
        }
        self::assertNotSame([], $this->load());
    }
}
