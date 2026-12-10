<?php

declare(strict_types=1);

use PHPUnit\Framework\TestCase;

final class CoreVersionsTest extends TestCase
{
    private string $root;

    protected function setUp(): void
    {
        $this->root = sys_get_temp_dir() . '/wordpress-core-versions-' . bin2hex(random_bytes(6));
        $this->core('image', '7.2.1');
        $this->core('volume', '7.2');
    }

    protected function tearDown(): void
    {
        foreach (['image', 'volume'] as $name) {
            unlink("$this->root/$name/wp-includes/version.php");
            rmdir("$this->root/$name/wp-includes");
            rmdir("$this->root/$name");
        }
        rmdir($this->root);
    }

    private function core(string $name, string $version): void
    {
        mkdir("$this->root/$name/wp-includes", 0700, true);
        file_put_contents(
            "$this->root/$name/wp-includes/version.php",
            "<?php\n\$wp_version = '$version';\n\$wp_db_version = 60717;\n"
        );
    }

    public function testPrintsTheVersionOfEachCoreInArgumentOrder(): void
    {
        $script = dirname(__DIR__, 6) . '/roles/web-app-wordpress/files/php/core_versions.php';
        $command = implode(' ', array_map('escapeshellarg', [
            PHP_BINARY, $script, "$this->root/image", "$this->root/volume",
        ]));

        exec($command, $output, $code);

        $this->assertSame(0, $code);
        $this->assertSame(['7.2.1', '7.2'], $output);
    }
}
