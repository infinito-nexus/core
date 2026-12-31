<?php

declare(strict_types=1);

use PHPUnit\Framework\TestCase;

final class NetworkDomainTest extends TestCase
{
    /**
     * @param array<string, list<string>> $tables first row per table of the database
     * @param string $host DB_HOST of wp-config.php
     * @param string $listens address the database answers at
     * @return array{0: int, 1: string} exit code and output of the script
     */
    private function domain(array $tables, string $host = 'database', string $listens = 'database:3306'): array
    {
        $script = (string) file_get_contents(dirname(__DIR__, 5) . '/files/php/multisite/network_domain.php');
        $process = proc_open(
            [PHP_BINARY, '-d', 'auto_prepend_file=' . __DIR__ . '/network_stubs.php'],
            [['pipe', 'r'], ['pipe', 'w'], ['pipe', 'w']],
            $pipes,
            null,
            ['STUB_TABLES' => json_encode($tables), 'STUB_HOST' => $host, 'STUB_LISTENS' => $listens]
        );
        $this->assertIsResource($process);
        fwrite($pipes[0], str_replace('new mysqli(', 'new DatabaseStub(', $script));
        fclose($pipes[0]);
        $output = (string) stream_get_contents($pipes[1]);
        fclose($pipes[1]);
        fclose($pipes[2]);

        return [proc_close($process), $output];
    }

    public function testANetworkNamesTheDomainItHas(): void
    {
        $this->assertSame([0, 'old.example.org'], $this->domain(['blog_site' => ['old.example.org']]));
    }

    public function testAnInstallationWithoutANetworkNamesNothing(): void
    {
        $this->assertSame([0, ''], $this->domain(['blog_options' => ['siteurl']]));
    }

    public function testANetworkTableWithoutARowNamesNothing(): void
    {
        $this->assertSame([0, ''], $this->domain(['blog_site' => []]));
    }

    public function testTheDatabaseIsAskedAtItsOwnPort(): void
    {
        $this->assertSame(
            [0, 'old.example.org'],
            $this->domain(['blog_site' => ['old.example.org']], 'database:3307', 'database:3307')
        );
    }
}
