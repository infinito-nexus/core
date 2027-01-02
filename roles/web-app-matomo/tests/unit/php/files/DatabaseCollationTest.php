<?php

declare(strict_types=1);

use PHPUnit\Framework\Attributes\PreserveGlobalState;
use PHPUnit\Framework\Attributes\RunTestsInSeparateProcesses;
use PHPUnit\Framework\TestCase;

#[RunTestsInSeparateProcesses]
#[PreserveGlobalState(false)]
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
        array_map(unlink(...), (array) glob($this->root . '/*.php'));
        rmdir($this->root);
    }

    /**
     * @param array<string, string> $database section database of config.ini.php
     * @param array<string, string> $login charset and collation of the column login
     * @return string output of the script, STOPPED at its end when it gave up
     */
    private function deploy(array $database, array $login): string
    {
        $script = (string) file_get_contents(dirname(__DIR__, 4) . '/files/php/database_collation.php');
        file_put_contents($this->root . '/deploy.php', str_replace('/var/www/html', $this->root, $script));
        putenv('STUB_DATABASE=' . json_encode($database));
        putenv('STUB_LOGIN=' . json_encode($login));
        ob_start();
        try {
            require $this->root . '/deploy.php';
        } catch (RuntimeException) {
            echo "STOPPED\n";
        }

        return (string) ob_get_clean();
    }

    public function testNewTablesFollowTheUserTable(): void
    {
        $output = $this->deploy(
            ['dbname' => 'matomo', 'charset' => 'utf8mb4', 'collation' => 'utf8mb4_uca1400_ai_ci'],
            ['charset' => 'utf8mb4', 'collation' => 'utf8mb4_general_ci']
        );

        $saved = json_encode(['dbname' => 'matomo', 'charset' => 'utf8mb4', 'collation' => 'utf8mb4_general_ci']);
        $this->assertSame("SAVED {$saved}\nCHANGED\n", $output);
    }

    public function testAMissingCollationIsStored(): void
    {
        $output = $this->deploy(
            ['charset' => 'utf8'],
            ['charset' => 'utf8mb3', 'collation' => 'utf8mb3_general_ci']
        );

        $saved = json_encode(['charset' => 'utf8', 'collation' => 'utf8mb3_general_ci']);
        $this->assertSame("SAVED {$saved}\nCHANGED\n", $output);
    }

    public function testAMatchingCollationIsNotSaved(): void
    {
        $same = ['charset' => 'utf8mb4', 'collation' => 'utf8mb4_general_ci'];

        $this->assertSame('', $this->deploy($same, $same));
    }

    public function testAnotherCharacterSetStopsWithoutSaving(): void
    {
        $this->assertSame("STOPPED\n", $this->deploy(
            ['charset' => 'utf8mb4', 'collation' => 'utf8mb4_general_ci'],
            ['charset' => 'utf8mb3', 'collation' => 'utf8mb3_general_ci']
        ));
    }
}
