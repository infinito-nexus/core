<?php

declare(strict_types=1);

use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;

final class SigninLogStandardError
{
    public static string $written = '';

    public mixed $context;

    public function stream_open(string $path): bool
    {
        return $path === 'php://stderr';
    }

    public function stream_write(string $data): int
    {
        self::$written .= $data;

        return strlen($data);
    }
}

final class SigninLogHooks
{
    public static array $registered = [];

    public static array $running = [];
}

function add_action(string $hook, callable $callback, int $priority = 10, int $acceptedArgs = 1): bool
{
    SigninLogHooks::$registered[$hook][] = [$callback, $acceptedArgs];

    return true;
}

function add_filter(string $hook, callable $callback, int $priority = 10, int $acceptedArgs = 1): bool
{
    return add_action($hook, $callback, $priority, $acceptedArgs);
}

function doing_filter(string $hook): bool
{
    return in_array($hook, SigninLogHooks::$running, true);
}

function get_user_by(string $field, string $value): WP_User|false
{
    $accounts = ['login' => 'bob-writer', 'email' => 'bob@blog.example'];
    $compared = preg_replace('/\p{C}/u', '', trim(strip_tags($value)));

    return $compared === $accounts[$field] ? new WP_User('bob-writer') : false;
}

final class WP_User
{
    public function __construct(public string $user_login)
    {
    }
}

final class InfinitoSigninLogTest extends TestCase
{
    private const PLUGIN = '/roles/web-app-wordpress/files/mu-plugins/infinito-signin-log.php';

    private const DOCKER_LINE_BYTES = 16384;

    private const VISITOR = '203.0.113.7';

    public static function setUpBeforeClass(): void
    {
        defined('ABSPATH') || define('ABSPATH', '/');
        require_once dirname(__DIR__, 7) . self::PLUGIN;
    }

    /**
     * @param string $hook                 the hook WordPress fires
     * @param list<mixed> $args             its arguments
     * @param array<string, string> $server the request's `$_SERVER`
     * @param list<string> $running         filters WordPress is inside of at that moment
     * @return array{list<string>, list<mixed>} the lines written to the standard error and what the callbacks returned
     */
    private function fire(string $hook, array $args, array $server = [], array $running = []): array
    {
        $before = $_SERVER;
        $_SERVER = $server + ['HTTP_X_REAL_IP' => self::VISITOR, 'REMOTE_ADDR' => '172.30.1.10'];
        SigninLogHooks::$running = $running;
        SigninLogStandardError::$written = '';
        $returned = [];
        stream_wrapper_unregister('php');
        stream_wrapper_register('php', SigninLogStandardError::class);
        try {
            foreach (SigninLogHooks::$registered[$hook] as [$callback, $acceptedArgs]) {
                $returned[] = $callback(...array_slice($args, 0, $acceptedArgs));
            }
        } finally {
            stream_wrapper_restore('php');
            $_SERVER = $before;
        }
        $written = rtrim(SigninLogStandardError::$written, "\n");

        return [$written === '' ? [] : explode("\n", $written), $returned];
    }

    /**
     * @param string $hook                 the hook WordPress fires
     * @param list<mixed> $args             its arguments
     * @param array<string, string> $server the request's `$_SERVER`
     * @return array<string, string> the only line the hook writes, decoded
     */
    private function line(string $hook, array $args, array $server = []): array
    {
        [$lines] = $this->fire($hook, $args, $server);
        self::assertCount(1, $lines);
        self::assertLessThan(self::DOCKER_LINE_BYTES, strlen($lines[0]));

        return json_decode($lines[0], true, flags: JSON_THROW_ON_ERROR);
    }

    public function testARefusedFormSignInNamesTheAccountAndTheVisitor(): void
    {
        self::assertSame(
            ['event' => 'signin_failed', 'user' => 'bob-writer', 'srcip' => self::VISITOR],
            $this->line('wp_login_failed', ['bob-writer'])
        );
    }

    public function testAnAcceptedSignInNamesTheAccountAndTheVisitor(): void
    {
        self::assertSame(
            ['event' => 'signin_succeeded', 'user' => 'ada-admin', 'srcip' => self::VISITOR],
            $this->line('wp_login', ['ada-admin'])
        );
    }

    public function testOnlyAnAcceptedXmlRpcPasswordWritesALineOfItsOwn(): void
    {
        $user = new WP_User('bob-writer');
        self::assertSame([[], [$user]], $this->fire('authenticate', [$user]));

        define('XMLRPC_REQUEST', true);
        self::assertSame([[], [null]], $this->fire('authenticate', [null]));
        self::assertSame([$user], $this->fire('authenticate', [$user])[1]);
        self::assertSame(
            ['event' => 'signin_succeeded', 'user' => 'bob-writer', 'srcip' => self::VISITOR],
            $this->line('authenticate', [$user])
        );
    }

    public function testARefusedApplicationPasswordNamesTheAccountButNeverThePassword(): void
    {
        self::assertSame(
            ['event' => 'signin_failed', 'user' => 'bob-writer', 'srcip' => self::VISITOR],
            $this->line('application_password_failed_authentication', [], [
                'PHP_AUTH_USER' => 'bob-writer',
                'PHP_AUTH_PW' => 'S3CRET-TYPED',
            ])
        );
    }

    /**
     * @return array<string, array{string}> a name for which WordPress finds the account `bob-writer`
     */
    public static function namesOfTheSameAccount(): array
    {
        return [
            'spaces before it' => [str_repeat(' ', 300) . 'bob-writer'],
            'a tag before it' => ['<' . str_repeat('a', 300) . '>bob-writer'],
            'characters the database ignores' => [str_repeat("\u{200B}", 34) . 'bob-writer'],
            'its email address' => ['bob@blog.example'],
        ];
    }

    #[DataProvider('namesOfTheSameAccount')]
    public function testNoWayToWriteANameHidesTheAccountItReaches(string $sent): void
    {
        self::assertSame('bob-writer', $this->line('wp_login_failed', [$sent])['user']);
        self::assertSame(
            'bob-writer',
            $this->line('application_password_failed_authentication', [], ['PHP_AUTH_USER' => $sent])['user']
        );
    }

    public function testAnApplicationPasswordRefusedInsideTheSignInLeavesTheLineToTheSignIn(): void
    {
        [$lines] = $this->fire(
            'application_password_failed_authentication',
            [],
            ['PHP_AUTH_USER' => 'bob-writer'],
            ['authenticate']
        );

        self::assertSame([], $lines);
    }

    /**
     * @return array<string, array{string, string}> the name a visitor sends and the name the line must hold
     */
    public static function hostileNames(): array
    {
        return [
            'a line break' => ["evil\n{\"event\":\"signin_succeeded\"}", "evil\n{\"event\":\"signin_succeeded\"}"],
            'quotes' => ['ev"il\'\\', 'ev"il\'\\'],
            '20,000 characters' => [str_repeat('A', 20000), str_repeat('A', 100)],
            'bytes that are no UTF-8' => [str_repeat("\xFF", 9000), str_repeat("\u{FFFD}", 100)],
        ];
    }

    #[DataProvider('hostileNames')]
    public function testAHostileNameStaysOneShortLine(string $sent, string $logged): void
    {
        self::assertSame($logged, $this->line('wp_login_failed', [$sent])['user']);
    }

    public function testAnAddressLineOfRawBytesFallsBackToTheConnectingAddress(): void
    {
        $line = $this->line('wp_login_failed', ['bob-writer'], ['HTTP_X_REAL_IP' => str_repeat("\xFF", 9000)]);

        self::assertSame('172.30.1.10', $line['srcip']);
    }

    public function testAForgedForwardedAddressIsIgnored(): void
    {
        $line = $this->line('wp_login_failed', ['bob-writer'], ['HTTP_X_FORWARDED_FOR' => '192.0.2.66']);

        self::assertSame(self::VISITOR, $line['srcip']);
    }
}
