<?php

declare(strict_types=1);

use PHPUnit\Framework\TestCase;

final class HoldUpdaterTest extends TestCase
{
    private const SCRIPT = '/roles/web-app-wordpress/files/php/hold_updater.php';

    private const UPGRADER = <<<'PHP'
        <?php
        final class WP_Upgrader
        {
            public static function create_lock($name)
            {
                file_put_contents(ABSPATH . 'asked', $name);
                return !file_exists(ABSPATH . 'held');
            }
        }
        PHP;

    private string $root;

    protected function setUp(): void
    {
        $this->root = sys_get_temp_dir() . '/wordpress-hold-updater-' . bin2hex(random_bytes(6)) . '/';
        mkdir($this->root . 'wp-admin/includes', 0700, true);
        file_put_contents($this->root . 'wp-admin/includes/class-wp-upgrader.php', self::UPGRADER);
    }

    protected function tearDown(): void
    {
        unlink($this->root . 'wp-admin/includes/class-wp-upgrader.php');
        @unlink($this->root . 'asked');
        @unlink($this->root . 'held');
        rmdir($this->root . 'wp-admin/includes');
        rmdir($this->root . 'wp-admin');
        rmdir($this->root);
    }

    /**
     * @param string $constants PHP code that stands for the wp-config.php of the site
     * @return array{0: int, 1: string} exit code and stdout
     */
    private function hold(string $constants): array
    {
        $code = "define('ABSPATH', " . var_export($this->root, true) . '); ' . $constants
            . ' require ' . var_export(dirname(__DIR__, 6) . self::SCRIPT, true) . ';';
        exec(implode(' ', array_map('escapeshellarg', [PHP_BINARY, '-r', $code])) . ' 2>/dev/null', $output, $exit);
        return [$exit, implode("\n", $output)];
    }

    public function testAFreeUpdaterIsLocked(): void
    {
        [$exit, $stdout] = $this->hold('');

        $this->assertSame(0, $exit);
        $this->assertStringContainsString('[CHANGED]', $stdout);
        $this->assertSame('auto_updater', file_get_contents($this->root . 'asked'));
    }

    public function testARunningUpdateIsReportedAsFailure(): void
    {
        touch($this->root . 'held');

        $this->assertSame([1, ''], $this->hold(''));
    }

    public function testASiteWithoutBackgroundUpdatesTakesNoLock(): void
    {
        [$exit, $stdout] = $this->hold("define('WP_AUTO_UPDATE_CORE', false);");

        $this->assertSame(0, $exit);
        $this->assertStringContainsString('[UNCHANGED]', $stdout);
        $this->assertFileDoesNotExist($this->root . 'asked');
    }

    public function testASiteThatUpdatesMinorReleasesIsLocked(): void
    {
        [$exit] = $this->hold("define('WP_AUTO_UPDATE_CORE', 'minor');");

        $this->assertSame(0, $exit);
        $this->assertFileExists($this->root . 'asked');
    }
}
