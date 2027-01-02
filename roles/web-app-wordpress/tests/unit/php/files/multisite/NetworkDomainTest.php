<?php

declare(strict_types=1);

use PHPUnit\Framework\Attributes\PreserveGlobalState;
use PHPUnit\Framework\Attributes\RunTestsInSeparateProcesses;
use PHPUnit\Framework\TestCase;

#[RunTestsInSeparateProcesses]
#[PreserveGlobalState(false)]
final class NetworkDomainTest extends TestCase
{
    private string $file;

    protected function setUp(): void
    {
        $this->file = (string) tempnam(sys_get_temp_dir(), 'network');
    }

    protected function tearDown(): void
    {
        unlink($this->file);
    }

    /**
     * @param array<string, list<string>> $tables first row per table of the database
     * @param string $host DB_HOST of wp-config.php
     * @param string $listens address the database answers at
     * @return string output of the script
     */
    private function domain(array $tables, string $host = 'database', string $listens = 'database:3306'): string
    {
        $script = (string) file_get_contents(dirname(__DIR__, 5) . '/files/php/multisite/network_domain.php');
        file_put_contents($this->file, str_replace('new mysqli(', 'new DatabaseStub(', $script));
        putenv('STUB_TABLES=' . json_encode($tables));
        putenv("STUB_HOST={$host}");
        putenv("STUB_LISTENS={$listens}");
        require __DIR__ . '/network_stubs.php';
        ob_start();
        try {
            require $this->file;
        } finally {
            $output = (string) ob_get_clean();
        }

        return $output;
    }

    public function testANetworkNamesTheDomainItHas(): void
    {
        $this->assertSame('old.example.org', $this->domain(['blog_site' => ['old.example.org']]));
    }

    public function testAnInstallationWithoutANetworkNamesNothing(): void
    {
        $this->assertSame('', $this->domain(['blog_options' => ['siteurl']]));
    }

    public function testANetworkTableWithoutARowNamesNothing(): void
    {
        $this->assertSame('', $this->domain(['blog_site' => []]));
    }

    public function testTheDatabaseIsAskedAtItsOwnPort(): void
    {
        $this->assertSame(
            'old.example.org',
            $this->domain(['blog_site' => ['old.example.org']], 'database:3307', 'database:3307')
        );
    }
}
