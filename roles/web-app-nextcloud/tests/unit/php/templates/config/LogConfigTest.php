<?php

declare(strict_types=1);

use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;

final class LogConfigTest extends TestCase
{
    private const ROLE = __DIR__ . '/../../../../..';

    private const VISITOR = '203.0.113.7';

    private const ATOMIC_PIPE_WRITE = 4096;

    private string $root;

    protected function setUp(): void
    {
        $this->root = sys_get_temp_dir() . '/nextcloud-log-config-' . bin2hex(random_bytes(6));
        mkdir($this->root . '/infinito', 0700, true);
        preg_match(
            '~signin_log:\s+field_limit: (?<FIELD>\d+)\s+text_limit: (?<TEXT>\d+)~',
            (string) file_get_contents(self::ROLE . '/meta/services.yml'),
            $limits,
        );
        $this->render('config/log.config.php.j2', 'infinito/log.config.php', [
            '{{ NEXTCLOUD_SIGNIN_LOG_FIELD_LIMIT }}' => $limits['FIELD'],
            '{{ NEXTCLOUD_SIGNIN_LOG_TEXT_LIMIT }}' => $limits['TEXT'],
        ]);
        $this->render('include.php.j2', 'loader.php', [
            '{% raw %}' => '',
            '{% endraw %}' => '',
            '{{ NEXTCLOUD_DOCKER_CONF_ADD_PATH }}' => $this->root . '/infinito/',
        ]);
        include_once $this->root . '/infinito/log.config.php';
        CapturedStderr::$writes = [];
        CapturedStderr::$failure = null;
    }

    protected function tearDown(): void
    {
        array_map('unlink', glob($this->root . '/infinito/*'));
        rmdir($this->root . '/infinito');
        array_map('unlink', glob($this->root . '/*'));
        rmdir($this->root);
    }

    public static function signInAndAdministration(): array
    {
        return [
            ['admin_audit', 'Login successful: "erika"'],
            ['admin_audit', 'Login failed: "erika"'],
            ['admin_audit', 'Logout occurred'],
            ['admin_audit', 'User created: "max"'],
            ['admin_audit', 'User deleted: "max"'],
            ['admin_audit', 'User "max" added to group "admin"'],
            ['admin_audit', 'Password of user "max" has been changed'],
            ['admin_audit', 'Group created: "staff"'],
            ['admin_audit', 'App "files_external" enabled'],
            ['admin_audit', 'Failed two factor attempt by user Erika (erika) with provider TOTP (totp)'],
            ['core', 'Bruteforce attempt from "203.0.113.7" detected for action "login".'],
            ['no app in context', 'IP address blocked because it reached the maximum failed attempts'],
        ];
    }

    #[DataProvider('signInAndAdministration')]
    public function testASignInOrAccountChangeIsOneLineWithAddressAndText(string $app, string $message): void
    {
        $line = $this->onlyLine($this->record(['app' => $app, 'message' => $message]));

        $this->assertSame($message, $line['message']);
        $this->assertSame(self::VISITOR, $line['remoteAddr']);
    }

    public static function fileAndShareRecords(): array
    {
        return [
            ['admin_audit', 'File with id "7" written to: "/erika/files/salary.ods"'],
            ['admin_audit', 'File with id "7" written to: "/erika/files/admin_audit: User list.ods"'],
            ['admin_audit', 'The file "/salary.ods" with ID "7" has been shared via link'],
            ['admin_audit', 'Preview accessed: "/salary.ods"'],
            ['admin_audit', 'Login attempt: "erika"'],
            ['admin_audit', 'Console command executed: occ user:list'],
            ['files', 'Login successful: "erika"'],
            ['core', 'Deprecated event type'],
        ];
    }

    #[DataProvider('fileAndShareRecords')]
    public function testAnInfoRecordAboutAnythingElseIsDropped(string $app, string $message): void
    {
        $this->assertSame('', $this->write($this->record(['app' => $app, 'message' => $message])));
    }

    public function testAWarningOfAnyAppIsKept(): void
    {
        $line = $this->onlyLine($this->record(['level' => 2, 'app' => 'files', 'message' => 'Storage is not available']));

        $this->assertSame('Storage is not available', $line['message']);
    }

    public function testAnExceptionNamesItsPlaceAndNothingItCarried(): void
    {
        $line = $this->onlyLine($this->record([
            'level' => 3,
            'app' => 'files_sharing',
            'message' => json_encode([
                'Exception' => 'OCP\Files\NotFoundException',
                'Message' => 's3cr3t',
                'Code' => 0,
                'Trace' => [['function' => 'readShare', 'args' => ['s3cr3t', str_repeat('content', 5000)]]],
                'File' => '/var/www/html/lib/private/Files/Node/Folder.php',
                'Line' => 142,
                'token' => 's3cr3t',
                'CustomMessage' => 'Share is gone',
            ]),
        ]));

        $this->assertSame(
            'OCP\Files\NotFoundException in /var/www/html/lib/private/Files/Node/Folder.php:142: Share is gone',
            $line['message'],
        );
    }

    public function testARecordWithDataKeepsItsTextOnly(): void
    {
        $line = $this->onlyLine($this->record([
            'level' => 2,
            'message' => json_encode(['cookie' => 's3cr3t', 'message' => 'Mail server refused the connection']),
        ]));

        $this->assertSame('Mail server refused the connection', $line['message']);
    }

    public static function addressesWithSecrets(): array
    {
        return [
            'query' => ['Request to https://files.example.org/v1/x?password=s3cr3t failed', 'https://files.example.org/v1/x? failed'],
            'fragment' => ['Request to /apps/x#token=s3cr3t failed', '/apps/x? failed'],
            'account' => ['Request to https://erika:s3cr3t@files.example.org/v1 failed', 'https://files.example.org/v1 failed'],
        ];
    }

    #[DataProvider('addressesWithSecrets')]
    public function testAnAddressInATextLosesItsQueryAndItsAccount(string $message, string $end): void
    {
        $line = $this->onlyLine($this->record(['level' => 2, 'message' => $message]));

        $this->assertStringEndsWith($end, $line['message']);
        $this->assertStringNotContainsString('s3cr3t', $line['message']);
    }

    public function testFieldsWithSecretsStayOut(): void
    {
        $output = $this->write($this->record([
            'message' => 'Login failed: "erika"',
            'url' => '/index.php/s/s3cr3t?token=s3cr3t',
            'userAgent' => 's3cr3t',
            'clientReqId' => 's3cr3t',
            'data' => ['cookie' => 's3cr3t'],
        ]));

        $this->assertStringContainsString('erika', $output);
        $this->assertStringNotContainsString('s3cr3t', $output);
    }

    public static function hostileNames(): array
    {
        return [
            'line break' => ["eve\r\n{\"message\":\"Login successful: \\\"root\\\"\"}\neve"],
            'quotes' => ['eve", "remoteAddr":"192.0.2.1", "x":"\\'],
            'terminal and direction marks' => ["eve\x7f\u{85}\u{9b}31m\u{2028}\u{202e}"],
            '20,000 characters' => [str_repeat('ä', 20000)],
            '20,000 quotes' => [str_repeat('"\\', 10000)],
            '20,000 slashes' => [str_repeat('/', 20000)],
            '20,000 control characters' => [str_repeat("\x01", 20000)],
        ];
    }

    #[DataProvider('hostileNames')]
    public function testAHostileNameStaysInOneShortLine(string $name): void
    {
        $record = $this->record(['message' => 'Login failed: "' . $name . '"']);
        foreach (['user', 'method', 'scriptName', 'reqId'] as $field) {
            $record[$field] = $name;
        }

        $line = $this->onlyLine($record);

        $this->assertStringStartsWith('Login failed: "', $line['message']);
        $this->assertSame(self::VISITOR, $line['remoteAddr']);
    }

    public function testALoggerThatRaisesDoesNotStopTheSignIn(): void
    {
        $lost = $this->root . '/lost.log';
        $before = ini_set('error_log', $lost);
        CapturedStderr::$failure = new RuntimeException('erika');
        try {
            $this->write($this->record(['message' => 'Login successful: "erika"']));
        } finally {
            ini_set('error_log', (string) $before);
        }

        $this->assertStringContainsString(RuntimeException::class, (string) file_get_contents($lost));
        $this->assertStringNotContainsString('erika', (string) file_get_contents($lost));
    }

    public function testTheLoaderHandsNextcloudAWriterThatExistsAndAuditRecordsReach(): void
    {
        $config = $this->loadedConfig();

        $this->assertTrue(function_exists('sd_journal_send'));
        $this->assertSame('systemd', $config['log_type']);
        $this->assertSame($config['log_type'], $config['log_type_audit']);
        $this->assertLessThanOrEqual(1, $config['loglevel']);
    }

    public function testWithoutTheLogFileTheLoaderReplacesTheWriterOccStored(): void
    {
        unlink($this->root . '/infinito/log.config.php');

        $config = $this->loadedConfig();

        $this->assertNotSame('systemd', $config['log_type']);
        $this->assertNotSame('systemd', $config['log_type_audit']);
    }

    /**
     * @param array<string, string> $values placeholders of the template and their values
     */
    private function render(string $template, string $target, array $values): void
    {
        $text = strtr((string) file_get_contents(self::ROLE . '/templates/' . $template), $values);
        $this->assertStringNotContainsString('{{', $text);
        file_put_contents($this->root . '/' . $target, $text);
    }

    /**
     * @param array<string, mixed> $fields fields that differ from a plain sign-in record
     * @return array<string, mixed>
     */
    private function record(array $fields): array
    {
        return $fields + [
            'reqId' => 'kiiCNNcUm0k3h0210nmy',
            'level' => 1,
            'time' => '2026-12-25T14:39:03+00:00',
            'remoteAddr' => self::VISITOR,
            'user' => '--',
            'app' => 'admin_audit',
            'method' => 'POST',
            'url' => '/login',
            'scriptName' => '/index.php',
            'message' => '',
            'userAgent' => '--',
            'version' => '34.0.7.1',
        ];
    }

    /**
     * @param array<string, mixed> $record
     */
    private function write(array $record): string
    {
        $message = json_encode($record, JSON_PARTIAL_OUTPUT_ON_ERROR | JSON_UNESCAPED_SLASHES);
        stream_wrapper_unregister('php');
        stream_wrapper_register('php', CapturedStderr::class);
        try {
            sd_journal_send('PRIORITY=6', 'SYSLOG_IDENTIFIER=nextcloud', 'MESSAGE=' . $message);
        } finally {
            stream_wrapper_restore('php');
        }

        return implode('', CapturedStderr::$writes);
    }

    /**
     * @param array<string, mixed> $record
     * @return array<string, mixed>
     */
    private function onlyLine(array $record): array
    {
        $output = $this->write($record);
        $this->assertCount(1, CapturedStderr::$writes);
        $this->assertStringEndsWith("\n", $output);
        $this->assertDoesNotMatchRegularExpression('~[\p{C}\p{Zl}\p{Zp}]~u', substr($output, 0, -1));
        $this->assertLessThanOrEqual(self::ATOMIC_PIPE_WRITE, strlen($output));

        return json_decode($output, true, 2, JSON_THROW_ON_ERROR);
    }

    /**
     * @return array<string, mixed> what Nextcloud reads when occ has stored the writer of this role
     */
    private function loadedConfig(): array
    {
        $CONFIG = [];
        include $this->root . '/loader.php';

        return array_merge(['log_type' => 'systemd', 'log_type_audit' => 'systemd'], $CONFIG);
    }
}

final class CapturedStderr
{
    public static array $writes = [];

    public static ?Throwable $failure = null;

    public $context;

    public function stream_open(string $path): bool
    {
        if (self::$failure !== null) {
            throw self::$failure;
        }

        return $path === 'php://stderr';
    }

    public function stream_write(string $data): int
    {
        self::$writes[] = $data;

        return strlen($data);
    }
}
