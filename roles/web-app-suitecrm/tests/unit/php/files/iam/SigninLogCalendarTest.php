<?php

declare(strict_types=1);

use App\Extension\Iam\backend\Security\SigninLog;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\Attributes\PreserveGlobalState;
use PHPUnit\Framework\Attributes\RunTestsInSeparateProcesses;
use PHPUnit\Framework\TestCase;

require_once __DIR__ . '/framework.php';
require_once dirname(__DIR__, 7) . '/roles/web-app-suitecrm/files/php/iam/signin_log.php';

final class SigninLogDatabase
{
    /**
     * @param array<string, int> $protected quoted name to the number of its accounts with the authenticator app
     */
    public function __construct(private readonly array $protected, private readonly bool $answers)
    {
    }

    public function quoted(string $text): string
    {
        return "'" . addslashes($text) . "'";
    }

    public function getOne(string $sql): string|false
    {
        $name = explode(' AND user_name = ', $sql)[1];

        return $this->answers ? (string) ($this->protected[$name] ?? 0) : false;
    }
}

final class SigninLogDatabaseFactory
{
    public static ?SigninLogDatabase $database = null;

    public static function getInstance(): SigninLogDatabase
    {
        return self::$database ?? throw new LogicException('nobody may ask the database here');
    }
}

#[RunTestsInSeparateProcesses]
#[PreserveGlobalState(false)]
final class SigninLogCalendarTest extends TestCase
{
    private const VISITOR = '203.0.113.7';

    private const PASSWORD = 'made-up';

    private const REFUSED = ['X-WebDAV-Status: 403 Forbidden'];

    private string $stream;

    private SigninLog $log;

    protected function setUp(): void
    {
        class_alias(SigninLogDatabaseFactory::class, 'DBManagerFactory');
        putenv('AUTH_TYPE=native');
        putenv('SUITECRM_SIGNIN_LOG_FIELD_MAX_BYTES=256');
        $_SERVER['REMOTE_ADDR'] = self::VISITOR;
        $_SERVER['SCRIPT_NAME'] = '/legacy/vcal_server.php';
        $_SESSION = [];
        $this->stream = (string) tempnam(sys_get_temp_dir(), 'signin');
        $this->log = new SigninLog($this->stream);
    }

    protected function tearDown(): void
    {
        unlink($this->stream);
    }

    private function written(): string
    {
        return (string) file_get_contents($this->stream);
    }

    private static function line(string $account, string $reason = ''): string
    {
        return "signin result=failed way=calendar account=\"{$account}\" address=\"" . self::VISITOR . '"' . ($reason === '' ? '' : " reason={$reason}") . "\n";
    }

    private function sendPassword(string $account): void
    {
        $_SERVER['PHP_AUTH_USER'] = $account;
        $_SERVER['PHP_AUTH_PW'] = self::PASSWORD;
        $this->log->legacyHeaderPassword();
        class_alias(stdClass::class, 'HTTP_WebDAV_Server_vCal');
    }

    private function refuse(): void
    {
        $answer = ['login_user_name' => $_SERVER['PHP_AUTH_USER'], 'login_error' => 'Users: ERR_INVALID_PASSWORD'];
        $_SESSION = $answer + ['login_password' => $_SERVER['PHP_AUTH_PW']];
        $GLOBALS['responseHeaders'] = self::REFUSED;

        $this->log->legacyFinish();

        self::assertSame($answer, $_SESSION);
    }

    public static function refusedPasswords(): iterable
    {
        yield 'beside the identity provider' => ['AUTH_TYPE=saml', null, 'alice', 'method'];
        yield 'beside the directory' => ['AUTH_TYPE=ldap', null, 'alice', 'method'];
        yield 'without any method' => ['AUTH_TYPE', null, 'alice', 'method'];
        yield 'of an account with the authenticator app' => ['AUTH_TYPE=native', new SigninLogDatabase(["'alice'" => 1], true), 'alice', 'factor'];
        yield 'of a name whose quote reaches the database quoted' => ['AUTH_TYPE=native', new SigninLogDatabase(["'o\\'neill'" => 1], true), "o'neill", 'factor'];
        yield 'of two accounts of one name that both have the app' => ['AUTH_TYPE=native', new SigninLogDatabase(["'alice'" => 2], true), 'alice', 'factor'];
        yield 'nobody could check' => ['AUTH_TYPE=native', new SigninLogDatabase([], false), 'alice', 'check'];
    }

    #[DataProvider('refusedPasswords')]
    public function testARefusedPasswordNeverReachesSuiteCrm(string $method, ?SigninLogDatabase $database, string $account, string $reason): void
    {
        putenv($method);
        SigninLogDatabaseFactory::$database = $database;

        $this->sendPassword($account);
        $first = $_SERVER['PHP_AUTH_PW'];
        $this->refuse();
        $_SERVER['PHP_AUTH_PW'] = self::PASSWORD;
        $this->log->legacyHeaderPassword();

        self::assertNotContains($first, ['', self::PASSWORD]);
        self::assertNotContains($_SERVER['PHP_AUTH_PW'], ['', self::PASSWORD, $first]);
        self::assertSame($account, $_SERVER['PHP_AUTH_USER']);
        self::assertSame(self::line($account, $reason), $this->written());
    }

    public function testTheNativeMethodLetsSuiteCrmCompareThePassword(): void
    {
        SigninLogDatabaseFactory::$database = new SigninLogDatabase(["'bruno'" => 1], true);

        $this->sendPassword('alice');
        self::assertSame(self::PASSWORD, $_SERVER['PHP_AUTH_PW']);
        $this->refuse();

        self::assertSame(self::line('alice'), $this->written());
    }

    public function testARequestWithoutAPasswordInItsHeaderStaysAsItIs(): void
    {
        $sent = $_SERVER;

        $this->log->legacyHeaderPassword();

        self::assertSame($sent, $_SERVER);
    }

    public function testAnOpenSessionThatMayNotWriteLeavesNoReason(): void
    {
        putenv('AUTH_TYPE=saml');

        $this->sendPassword('alice');
        $_SESSION = ['authenticated_user_id' => 'id-of-alice'];
        $GLOBALS['responseHeaders'] = ['X-WebDAV-Status: 401 not authorized'];
        $this->log->legacyFinish();

        self::assertSame(self::line('alice'), $this->written());
    }

    #[DataProvider('calendarScripts')]
    public function testARefusedCalendarLeavesALine(string $script): void
    {
        $_SERVER['SCRIPT_NAME'] = $script;
        $_REQUEST['user_name'] = 'alice';
        $this->log->legacyFinish();
        self::assertSame('', $this->written());

        $GLOBALS['responseHeaders'] = self::REFUSED;
        $this->log->legacyFinish();

        self::assertSame(self::line('alice'), $this->written());
    }

    public static function calendarScripts(): iterable
    {
        yield 'own script' => ['/legacy/ical_server.php'];
        yield 'entry point of the form' => ['/legacy/index.php'];
    }

    public static function calendarAccounts(): iterable
    {
        $everything = ['user_id' => 'id-1', 'email' => 'alice@example.test', 'user_name' => 'alice'];
        yield 'id' => [$everything, '', 'decoy', 'id-1'];
        yield 'e-mail address' => [['user_id' => ''] + $everything, '', 'decoy', 'alice@example.test'];
        yield 'name' => [['user_name' => 'alice'], '', 'decoy', 'alice'];
        yield 'header without a name in the link' => [[], '', 'alice', 'alice'];
        yield 'path of the link' => [['user_name' => 'decoy'], '/type=ics&user_name=alice&key=made-up', '', 'alice'];
        yield 'path that hides the account behind two encodings' => [[], '/type=ics&user_name=decoy&z=1%26user_id%3D1', '', '1'];
        yield 'nobody' => [[], '', '', ''];
    }

    #[DataProvider('calendarAccounts')]
    public function testACalendarLinkNamesTheAccountItsKeyIsComparedWith(array $sent, string $path, string $header, string $account): void
    {
        putenv('AUTH_TYPE=saml');
        $_REQUEST = $sent;
        $_SERVER['SCRIPT_NAME'] = '/legacy/ical_server.php';
        $_SERVER['PATH_INFO'] = $path;
        $_SERVER['PHP_AUTH_USER'] = $header;
        $_SERVER['PHP_AUTH_PW'] = self::PASSWORD;
        $this->log->legacyHeaderPassword();
        $GLOBALS['responseHeaders'] = self::REFUSED;

        $this->log->legacyFinish();

        self::assertSame(self::line($account), $this->written());
    }

    public function testAFreeBusyCalendarNamesTheAccountOfItsPassword(): void
    {
        class_alias(stdClass::class, 'HTTP_WebDAV_Server_vCal');
        $_REQUEST = ['user_name' => 'decoy'];
        $_SERVER['PHP_AUTH_USER'] = 'alice';
        $GLOBALS['responseHeaders'] = self::REFUSED;

        $this->log->legacyFinish();

        self::assertSame(self::line('alice'), $this->written());
    }
}
