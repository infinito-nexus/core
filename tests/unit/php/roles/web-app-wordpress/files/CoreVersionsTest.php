<?php

declare(strict_types=1);

use PHPUnit\Framework\TestCase;

final class CoreVersionsTest extends TestCase
{
    private string $root;

    protected function setUp(): void
    {
        $this->root = sys_get_temp_dir() . '/wordpress-core-versions-' . bin2hex(random_bytes(6));
        $this->core('image', "<?php\n\$wp_version = '7.2.1';\n\$wp_db_version = 60717;\n");
    }

    protected function tearDown(): void
    {
        foreach (['image', 'volume'] as $name) {
            @unlink("$this->root/$name/wp-includes/version.php");
            @rmdir("$this->root/$name/wp-includes");
            @rmdir("$this->root/$name");
        }
        @unlink("$this->root/executed");
        rmdir($this->root);
    }

    private function core(string $name, ?string $content): void
    {
        mkdir("$this->root/$name/wp-includes", 0700, true);
        if ($content !== null) {
            file_put_contents("$this->root/$name/wp-includes/version.php", $content);
        }
    }

    /**
     * Returns:
     *     The script's exit code and output lines for the image and the volume.
     */
    private function versions(): array
    {
        $script = dirname(__DIR__, 6) . '/roles/web-app-wordpress/files/php/core_versions.php';
        $command = implode(' ', array_map('escapeshellarg', [
            PHP_BINARY, $script, "$this->root/image", "$this->root/volume",
        ]));
        exec($command, $output, $code);
        return [$code, $output];
    }

    public function testPrintsTheVersionOfEachCoreInArgumentOrder(): void
    {
        $this->core('volume', "<?php\n\$wp_version = '7.2';\n");

        $this->assertSame([0, ['7.2.1', '7.2']], $this->versions());
    }

    public function testAnEmptyVersionFileReadsAsZero(): void
    {
        $this->core('volume', '');

        $this->assertSame([0, ['7.2.1', '0']], $this->versions());
    }

    public function testATruncatedVersionFileReadsAsZero(): void
    {
        $this->core('volume', "<?php\n/**\n * The WordPress version");

        $this->assertSame([0, ['7.2.1', '0']], $this->versions());
    }

    public function testAMissingVersionFileReadsAsZero(): void
    {
        $this->core('volume', null);

        $this->assertSame([0, ['7.2.1', '0']], $this->versions());
    }

    public function testAVolumeVersionFileIsReadWithoutRunningIt(): void
    {
        $marker = "$this->root/executed";
        $this->core('volume', "<?php\nfile_put_contents(" . var_export($marker, true) . ", '1');\n\$wp_version = '7.2';\n");

        $this->assertSame([0, ['7.2.1', '7.2']], $this->versions());
        $this->assertFileDoesNotExist($marker);
    }
}
