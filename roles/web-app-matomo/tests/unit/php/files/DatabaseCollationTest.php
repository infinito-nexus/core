<?php

declare(strict_types=1);

use PHPUnit\Framework\TestCase;

final class DatabaseCollationTest extends TestCase
{
    private string $root;

    protected function setUp(): void
    {
        $this->root = sys_get_temp_dir() . '/matomo-collation-' . bin2hex(random_bytes(6));
        mkdir($this->root, 0700);
        copy(__DIR__ . '/matomo_stubs.php', $this->root . '/index.php');
    }

    protected function tearDown(): void
    {
        unlink($this->root . '/index.php');
        rmdir($this->root);
    }

    /**
     * @param array<string, string> $database section database of config.ini.php
     * @param array<string, string> $login charset and collation of the column login
     * @return array{0: int, 1: string} exit code and output of the script, read from stdin as the role runs it
     */
    private function deploy(array $database, array $login): array
    {
        $script = (string) file_get_contents(dirname(__DIR__, 4) . '/files/php/database_collation.php');
        $process = proc_open(
            [PHP_BINARY],
            [['pipe', 'r'], ['pipe', 'w'], ['pipe', 'w']],
            $pipes,
            null,
            ['STUB_DATABASE' => json_encode($database), 'STUB_LOGIN' => json_encode($login)]
        );
        $this->assertIsResource($process);
        fwrite($pipes[0], str_replace('/var/www/html', $this->root, $script));
        fclose($pipes[0]);
        $output = (string) stream_get_contents($pipes[1]);
        fclose($pipes[1]);
        fclose($pipes[2]);

        return [proc_close($process), $output];
    }

    public function testNewTablesFollowTheUserTable(): void
    {
        [$code, $output] = $this->deploy(
            ['dbname' => 'matomo', 'charset' => 'utf8mb4', 'collation' => 'utf8mb4_uca1400_ai_ci'],
            ['charset' => 'utf8mb4', 'collation' => 'utf8mb4_general_ci']
        );

        $saved = json_encode(['dbname' => 'matomo', 'charset' => 'utf8mb4', 'collation' => 'utf8mb4_general_ci']);
        $this->assertSame([0, "SAVED {$saved}\nCHANGED\n"], [$code, $output]);
    }

    public function testAMissingCollationIsStored(): void
    {
        [$code, $output] = $this->deploy(
            ['charset' => 'utf8'],
            ['charset' => 'utf8mb3', 'collation' => 'utf8mb3_general_ci']
        );

        $saved = json_encode(['charset' => 'utf8', 'collation' => 'utf8mb3_general_ci']);
        $this->assertSame([0, "SAVED {$saved}\nCHANGED\n"], [$code, $output]);
    }

    public function testAMatchingCollationIsNotSaved(): void
    {
        $same = ['charset' => 'utf8mb4', 'collation' => 'utf8mb4_general_ci'];

        $this->assertSame([0, ''], $this->deploy($same, $same));
    }

    public function testAnotherCharacterSetStopsWithoutSaving(): void
    {
        $this->assertSame([1, ''], $this->deploy(
            ['charset' => 'utf8mb4', 'collation' => 'utf8mb4_general_ci'],
            ['charset' => 'utf8mb3', 'collation' => 'utf8mb3_general_ci']
        ));
    }
}
