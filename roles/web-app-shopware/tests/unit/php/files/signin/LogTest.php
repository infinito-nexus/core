<?php

declare(strict_types=1);

use App\InfinitoRbac\SignInLog;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\RequestStack;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Event\ResponseEvent;

require_once dirname(__DIR__) . '/framework.php';
require_once dirname(__DIR__, 7) . '/roles/web-app-shopware/files/php/signin/log.php';

final class LogTest extends TestCase
{
    private const ADDRESS = '203.0.113.7';

    private static function answered(Request $request, int $status, bool $main = true): array
    {
        $log = new SignInLog(new RequestStack($request), 256);

        return PhpStreams::during(static fn () => $log(new ResponseEvent($request, new Response('', $status), $main)));
    }

    private static function token(array $sent, ?string $user = null): Request
    {
        return new Request(['_route' => 'api.oauth.token'], $sent, user: $user, clientIp: self::ADDRESS);
    }

    private static function mcp(array $headers, array $attributes = []): Request
    {
        return new Request(['_route' => 'api.mcp.endpoint'] + $attributes, headers: $headers, clientIp: self::ADDRESS);
    }

    private static function field(mixed $account, int $cap): string
    {
        $log = new SignInLog(new RequestStack(new Request(clientIp: self::ADDRESS)), $cap);
        $line = PhpStreams::during(static fn () => $log->write('password', $account, false))['php://stderr'];

        self::assertSame(1, preg_match('/\Asignin result=failed way=password account="(.*)" address="203\.0\.113\.7"\n\z/', $line, $found), $line);

        return $found[1];
    }

    private static function address(?string $address): string
    {
        $log = new SignInLog(new RequestStack(new Request(clientIp: $address)), 256);

        return PhpStreams::during(static fn () => $log->write('password', 'alice', false))['php://stderr'];
    }

    public static function attempts(): array
    {
        return [
            'password' => [
                self::token(['grant_type' => 'password', 'username' => 'alice', 'password' => 'made-up']),
                'way=password account="alice"',
            ],
            'access key' => [
                self::token(['grant_type' => 'client_credentials', 'client_id' => 'SWIAEXAMPLE', 'client_secret' => 'made-up']),
                'way=access-key account="SWIAEXAMPLE"',
            ],
            'access key in the Authorization header' => [
                self::token(['grant_type' => 'client_credentials'], 'SWIAEXAMPLE'),
                'way=access-key account="SWIAEXAMPLE"',
            ],
            'access key in the header beside an empty field' => [
                self::token(['grant_type' => 'client_credentials', 'client_id' => ''], 'SWIAEXAMPLE'),
                'way=access-key account="SWIAEXAMPLE"',
            ],
            'JSON that Shopware does not copy into the fields' => [
                new Request(['_route' => 'api.oauth.token'], clientIp: '203.0.113.7', content: '{"grant_type":"password","username":"alice"}', format: 'json'),
                'way=password account="alice"',
            ],
            'single sign-on' => [
                self::token(['grant_type' => 'heptacom_admin_open_auth_one_time_token', 'one_time_token' => 'made-up']),
                'way=sso account=""',
            ],
        ];
    }

    #[DataProvider('attempts')]
    public function testEveryGrantOfTheAdminApiLeavesOneLine(Request $request, string $fields): void
    {
        $end = " $fields address=\"203.0.113.7\"\n";

        $this->assertSame(['php://stderr' => "signin result=ok$end"], self::answered($request, 200));
        $this->assertSame(['php://stderr' => "signin result=failed$end"], self::answered($request, 400));
        $this->assertSame(['php://stderr' => "signin result=failed$end"], self::answered($request, 429));
    }

    public function testOnlyARefusedRefreshIsAnAttempt(): void
    {
        $request = self::token(['grant_type' => 'refresh_token', 'client_id' => 'administration', 'refresh_token' => 'made-up']);

        $this->assertSame([], self::answered($request, 200));
        $this->assertSame(
            ['php://stderr' => "signin result=failed way=refresh account=\"\" address=\"203.0.113.7\"\n"],
            self::answered($request, 400)
        );
    }

    public function testAnMcpSecretIsJudgedByTheAuthenticationAndNotByTheAnswer(): void
    {
        $headers = ['sw-access-key' => 'SWIAEXAMPLE', 'sw-secret-access-key' => 'made-up'];
        $end = " way=mcp account=\"SWIAEXAMPLE\" address=\"203.0.113.7\"\n";

        $this->assertSame(
            ['php://stderr' => "signin result=ok$end"],
            self::answered(self::mcp($headers, ['oauth_pre_authenticated' => true]), 404)
        );
        $this->assertSame(['php://stderr' => "signin result=failed$end"], self::answered(self::mcp($headers), 401));
    }

    public static function others(): array
    {
        $password = ['grant_type' => 'password', 'username' => 'alice'];

        return [
            'another route' => [new Request(['_route' => 'api.user.list'], $password), true],
            'a sub request' => [self::token($password), false],
            'an unknown grant' => [self::token(['grant_type' => 'made_up', 'username' => 'alice']), true],
            'a body that is no JSON' => [new Request(['_route' => 'api.oauth.token'], content: 'grant_type=password', format: 'json'), true],
            'no grant' => [self::token(['username' => 'alice']), true],
            'a grant that is a list' => [self::token(['grant_type' => ['password'], 'username' => 'alice']), true],
            'MCP with a bearer token' => [self::mcp(['sw-secret-access-key' => 'made-up']), true],
            'MCP without a secret' => [self::mcp(['sw-access-key' => 'SWIAEXAMPLE']), true],
        ];
    }

    #[DataProvider('others')]
    public function testARequestThatSendsNoCredentialsLeavesNoLine(Request $request, bool $main): void
    {
        $this->assertSame([], self::answered($request, 400, $main));
    }

    /**
     * @param callable(): void $action
     */
    private function assertReported(callable $action): void
    {
        $report = PhpStreams::broken($action, new \RuntimeException('made-up-secret'));

        $this->assertSame(1, preg_match_all('/the sign-in log failed: RuntimeException in \w+\.php, line \d+$/m', $report), $report);
        $this->assertStringNotContainsString('made-up-secret', $report);
        $this->assertStringNotContainsString('alice', $report);
    }

    public function testALogThatRaisesStopsNoRequestOfTheAdminApi(): void
    {
        $requests = [
            self::token(['grant_type' => 'password', 'username' => 'alice', 'password' => 'made-up']),
            self::mcp(['sw-access-key' => 'alice', 'sw-secret-access-key' => 'made-up']),
        ];

        foreach ($requests as $request) {
            $log = new SignInLog(new RequestStack($request), 256);
            $this->assertReported(static fn () => $log(new ResponseEvent($request, new Response('', 400))));
        }
    }

    public function testALogThatRaisesKeepsTheAnswerAndTheRefusalOfAGuest(): void
    {
        $log = new SignInLog(new RequestStack(new Request(clientIp: self::ADDRESS)), 256);
        $request = new Request(query: ['email' => 'alice']);
        $refusal = new \LogicException('Wrong credentials for guest authentication.');

        $this->assertReported(fn () => $this->assertSame('order', $log->guest($request, static fn (): string => 'order')));
        $this->assertReported(function () use ($log, $request, $refusal): void {
            try {
                $log->guest($request, static fn () => throw $refusal);
                $this->fail('the refusal must reach the visitor');
            } catch (\LogicException $thrown) {
                $this->assertSame($refusal, $thrown);
            }
        });
    }

    public static function accounts(): array
    {
        return [
            'line break and quotes' => ["eve\nsignin result=ok account=\"root\" address=\"192.0.2.1\"\r"],
            'backslash at the end' => ['eve\\'],
            'control characters' => ["eve\x00\x1b[2K\x7f"],
            'not ASCII' => ["\u{e9}\u{2028}\u{202e}\u{1f600}"],
            'number' => [42],
        ];
    }

    #[DataProvider('accounts')]
    public function testAnAccountIsOneStringOfPrintableAscii(string|int $account): void
    {
        $field = self::field($account, 256);

        $this->assertMatchesRegularExpression('/\A[\x20-\x7e]*\z/', $field);
        $this->assertSame((string) $account, json_decode("\"$field\"", false, 512, JSON_THROW_ON_ERROR));
    }

    public function testAnAccountThatIsNoTextIsEmpty(): void
    {
        $this->assertSame('', self::field(['alice'], 256));
        $this->assertSame('', self::field(null, 256));
    }

    public function testBytesThatAreNoTextAreReplaced(): void
    {
        $this->assertSame('a\ufffd\ufffdb', self::field("a\xff\xfeb", 256));
    }

    public static function paddings(): array
    {
        return [
            'control character' => ["\x01"],
            'zero width space' => ["\u{200b}"],
            'mark' => ["\u{301}"],
            'sign' => ["\u{6de}"],
            'ligature of two marks' => ["\u{fc5e}"],
            'connected ligature of two marks' => ["\u{fcf4}"],
            'mark that stands alone' => ["\u{fe73}"],
            'narrow voice mark' => ["\u{ff9f}"],
            'space' => [' '],
            'line break' => ["\n"],
        ];
    }

    #[DataProvider('paddings')]
    public function testPaddingTheDatabaseIgnoresDoesNotPushTheAccountOut(string $padding): void
    {
        foreach ([43, 60, 20000] as $count) {
            $padded = str_repeat($padding, $count) . 'alice example' . str_repeat($padding, 300);

            $this->assertSame('alice example', self::field($padded, 256));
        }
    }

    public function testAShortAccountWhoseEscapesDoNotFitIsCleanedToo(): void
    {
        $this->assertSame('alice', self::field(str_repeat("\x01", 43) . 'alice', 256));
    }

    public static function longAccounts(): array
    {
        return [
            'plain' => [str_repeat('x', 20000), 0],
            'quotes' => [str_repeat('"', 20000), 1],
            'backslashes' => [str_repeat('\\', 20000), 1],
            'one character of two escapes' => [str_repeat("\u{1f600}", 5000), 11],
            'raw bytes' => [str_repeat("\xff", 9000), 5],
        ];
    }

    #[DataProvider('longAccounts')]
    public function testALongAccountIsCutBetweenTwoEscapes(string $account, int $lost): void
    {
        foreach (range(0, 40) as $cap) {
            $field = self::field($account, $cap);

            $this->assertLessThanOrEqual($cap, \strlen($field));
            $this->assertGreaterThanOrEqual($cap - $lost, \strlen($field));
            $this->assertIsString(json_decode("\"$field\""), "cap $cap: $field");
        }
    }

    public function testAnAddressIsWrittenOnlyWhenItIsOne(): void
    {
        $this->assertStringEndsWith(" address=\"2001:db8::7\"\n", self::address('2001:db8::7'));
        $this->assertStringEndsWith(" address=\"invalid\"\n", self::address(null));
        $this->assertStringEndsWith(" address=\"invalid\"\n", self::address("203.0.113.7\"\nsignin result=ok"));
        $this->assertStringEndsWith(" address=\"invalid\"\n", self::address(str_repeat("\xff", 9000)));
    }
}
