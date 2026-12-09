<?php

declare(strict_types=1);

use PHPUnit\Framework\TestCase;

final class UserTest extends TestCase
{
    private const SCRIPT = '/roles/web-app-shopware/files/php/admin/user.php';

    private const EXISTS_CHECK = "if (dal('search', 'user', ['username' => \$username]) === []) {";

    private const PASSWORD = 'S3cr3t with space';

    private const STUB = <<<'PHP'
        <?php
        namespace Symfony\Component\Console\Input {
            final class ArrayInput
            {
                public function __construct(public array $parameters)
                {
                }

                public function setInteractive(bool $interactive): void
                {
                }
            }
        }

        namespace Symfony\Component\Console\Output {
            final class StreamOutput
            {
                public function __construct($stream)
                {
                }
            }
        }

        namespace Symfony\Bundle\FrameworkBundle\Console {
            final class Application
            {
                public function __construct(object $kernel)
                {
                }

                public function setAutoExit(bool $autoExit): void
                {
                }

                public function setCatchExceptions(bool $catch): void
                {
                }

                public function run(\Symfony\Component\Console\Input\ArrayInput $input, object $output): int
                {
                    $parameters = $input->parameters;
                    $GLOBALS['STUB']['commands'][] = $parameters;
                    if ($parameters['command'] === 'user:create' && in_array($parameters['username'], $GLOBALS['STUB']['users'], true)) {
                        throw new \RuntimeException("User with username \"{$parameters['username']}\" already exists.");
                    }
                    if ($parameters['command'] === 'user:create') {
                        $GLOBALS['STUB']['users'][] = $parameters['username'];
                    }

                    return 0;
                }
            }
        }

        namespace {
            function env(string $key): string
            {
                return (string) getenv($key);
            }

            function guarded(string $step, callable $call): mixed
            {
                try {
                    return $call();
                } catch (Throwable $throwable) {
                    fwrite(STDERR, "{$step} failed\n");
                    exit(1);
                }
            }

            function container(): object
            {
                return new class {
                    public function get(string $id): object
                    {
                        return new stdClass();
                    }
                };
            }

            function dal(string $operation, string $entity, array $argument): array
            {
                return array_values(array_map(
                    static fn (string $username): array => ['id' => "id-{$username}", 'username' => $username],
                    array_filter($GLOBALS['STUB']['users'], static fn (string $username): bool => $username === $argument['username'])
                ));
            }

            $GLOBALS['STUB'] = [
                'users' => json_decode((string) getenv('STUB_USERS'), true),
                'commands' => [],
            ];
            register_shutdown_function(static function (): void {
                file_put_contents((string) getenv('STUB_LOG'), json_encode($GLOBALS['STUB']['commands']));
            });
        }
        PHP;

    /**
     * Feed the script on stdin to php with the console and the DAL stubbed.
     *
     * @param string $source the script to run
     * @param list<string> $users usernames the shop already holds
     * @return array{0: string, 1: int, 2: list<array<string, mixed>>} stderr, exit code and the console calls in order
     */
    private function runScript(string $source, array $users): array
    {
        $root = sys_get_temp_dir() . '/shopware-user-' . bin2hex(random_bytes(8));
        mkdir($root);
        file_put_contents("$root/stub.php", self::STUB);

        $process = proc_open(
            [PHP_BINARY, '-d', "auto_prepend_file=$root/stub.php"],
            [0 => ['pipe', 'r'], 1 => ['pipe', 'w'], 2 => ['pipe', 'w']],
            $pipes,
            null,
            [
                'ADMIN_USER' => 'administrator',
                'ADMIN_PASSWORD' => self::PASSWORD,
                'ADMIN_FIRST_NAME' => 'administrator',
                'ADMIN_LAST_NAME' => 'example.org',
                'ADMIN_EMAIL' => 'administrator@example.org',
                'STUB_USERS' => json_encode($users),
                'STUB_LOG' => "$root/log.json",
                'PATH' => (string) getenv('PATH'),
            ]
        );
        fwrite($pipes[0], $source);
        fclose($pipes[0]);
        stream_get_contents($pipes[1]);
        $stderr = (string) stream_get_contents($pipes[2]);
        fclose($pipes[1]);
        fclose($pipes[2]);
        $code = proc_close($process);

        $log = json_decode((string) file_get_contents("$root/log.json"), true);
        unlink("$root/log.json");
        unlink("$root/stub.php");
        rmdir($root);

        return [$stderr, $code, $log];
    }

    private static function source(): string
    {
        return (string) file_get_contents(dirname(__DIR__, 7) . self::SCRIPT);
    }

    public function testANewAdminIsCreatedAndGetsThePassword(): void
    {
        [$stderr, $code, $commands] = $this->runScript(self::source(), []);

        $this->assertSame(0, $code, $stderr);
        $this->assertSame(['user:create', 'user:change-password'], array_column($commands, 'command'));
        $this->assertSame([self::PASSWORD, self::PASSWORD], array_column($commands, '--password'));
    }

    public function testAnExistingAdminOnlyGetsThePasswordRealigned(): void
    {
        [$stderr, $code, $commands] = $this->runScript(self::source(), ['administrator']);

        $this->assertSame(0, $code, $stderr);
        $this->assertSame(['user:change-password'], array_column($commands, 'command'));
        $this->assertSame([self::PASSWORD], array_column($commands, '--password'));
    }

    public function testTheCheckRejectsAScriptThatCreatesAnExistingAdminAgain(): void
    {
        $mutant = str_replace(self::EXISTS_CHECK, 'if (true) {', self::source(), $replaced);
        $this->assertSame(1, $replaced, 'the script MUST look the admin up before it creates one');

        [, $code, $commands] = $this->runScript($mutant, ['administrator']);

        $this->assertSame(1, $code);
        $this->assertSame(['user:create'], array_column($commands, 'command'));
    }
}
