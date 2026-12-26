<?php

declare(strict_types=1);

use PHPUnit\Framework\TestCase;

final class LoginRbacServiceProviderTest extends TestCase
{
    private const DRIVER = <<<'PHP'
        <?php
        namespace Illuminate\Support {
            abstract class ServiceProvider
            {
                public function __construct(protected $app)
                {
                }
            }
        }

        namespace Illuminate\Support\Facades {
            final class Log
            {
                public static array $warnings = [];

                public static function warning(string $message, array $context): void
                {
                    self::$warnings[] = [$message, $context];
                }
            }
        }

        namespace Illuminate\Auth\Events {
            final class Failed
            {
                public function __construct(public string $guard, public $user, public array $credentials)
                {
                }
            }
        }

        namespace {
            $events = new class () {
                public array $listened = [];

                public function listen(string $event, string|Closure $listener): void
                {
                    $this->listened[$event] = $listener;
                }
            };
            $request = new class () {
                public function server(string $key): ?string
                {
                    return ['REMOTE_ADDR' => '203.0.113.9'][$key] ?? null;
                }

                public function ip(): string
                {
                    return '198.51.100.7';
                }
            };
            $app = new class (['events' => $events, 'request' => $request]) {
                public function __construct(private array $services)
                {
                }

                public function make(string $abstract): object
                {
                    return $this->services[$abstract];
                }
            };
            require getenv('PROVIDER');
            (new Infinito\SnipeItLoginRbac\LoginRbacServiceProvider($app))->boot();
            $events->listened[Illuminate\Auth\Events\Failed::class](new Illuminate\Auth\Events\Failed('web', null, [
                'username' => base64_decode(getenv('USERNAME_BASE64')),
                'password' => 'planted',
                'activated' => 1,
            ]));
            echo json_encode([
                'login' => $events->listened['Illuminate\Auth\Events\Login'],
                'warnings' => Illuminate\Support\Facades\Log::$warnings,
            ], JSON_THROW_ON_ERROR);
        }
        PHP;

    private static function packageDir(): string
    {
        return dirname(__DIR__, 8) . '/roles/web-app-snipe-it/files/php/login_rbac';
    }

    /**
     * Boot the provider and refuse one sign-in.
     *
     * @param string $username name the refused sign-in carries
     * @return array{login: string, warnings: list<array{0: string, 1: array<string, string>}>}
     */
    private function refuse(string $username): array
    {
        $driver = tempnam(sys_get_temp_dir(), 'snipeitloginrbacprovider');
        file_put_contents($driver, self::DRIVER);
        try {
            $process = proc_open(
                [PHP_BINARY, $driver],
                [1 => ['pipe', 'w'], 2 => ['pipe', 'w']],
                $pipes,
                null,
                [
                    'PROVIDER' => self::packageDir() . '/src/login_rbac_service_provider.php',
                    'USERNAME_BASE64' => base64_encode($username),
                ]
            );
            $stdout = (string) stream_get_contents($pipes[1]);
            $stderr = (string) stream_get_contents($pipes[2]);
            fclose($pipes[1]);
            fclose($pipes[2]);
            $code = proc_close($process);
        } finally {
            unlink($driver);
        }

        $this->assertSame(0, $code, $stderr);
        return json_decode($stdout, true, 512, JSON_THROW_ON_ERROR);
    }

    public function testBootListensToEverySignIn(): void
    {
        $this->assertSame('Infinito\SnipeItLoginRbac\SyncRolesOnLogin', $this->refuse('biber')['login']);
    }

    public function testARefusedSignInLogsOneWarningWithTheAddressOfApacheAndNoPassword(): void
    {
        $this->assertSame(
            [['Refused sign-in', ['address' => '203.0.113.9', 'user' => 'biber']]],
            $this->refuse('biber')['warnings']
        );
    }

    public function testTheLoggedUserNameIsShortAndHoldsNoControlCharacter(): void
    {
        foreach (
            [
                "biber\nforged\x1b[2J\0" => 'biber?forged?[2J?',
                "biber\u{2028}\u{202E}forged" => 'biber??forged',
                "biber\xff" => 'biber?',
                str_repeat('ü', 129) => str_repeat('ü', 128),
            ] as $username => $logged
        ) {
            $this->assertSame($logged, $this->refuse($username)['warnings'][0][1]['user']);
        }
    }

    public function testPackageDiscoveryFindsTheProviderAndTheAutoloaderItsClasses(): void
    {
        $composer = json_decode((string) file_get_contents(self::packageDir() . '/composer.json'), true);

        $this->assertSame(['Infinito\SnipeItLoginRbac\LoginRbacServiceProvider'], $composer['extra']['laravel']['providers']);
        $this->assertSame(['src/'], $composer['autoload']['classmap']);
        foreach (['login_rbac_service_provider.php' => 'LoginRbacServiceProvider', 'sync_roles_on_login.php' => 'SyncRolesOnLogin'] as $file => $class) {
            $this->assertMatchesRegularExpression(
                '/^namespace Infinito\\\\SnipeItLoginRbac;$.*^final class ' . $class . '\b/ms',
                (string) file_get_contents(self::packageDir() . '/src/' . $file)
            );
        }
    }
}
