<?php

declare(strict_types=1);

use Infinito\Magento\Smtp\Config;
use PHPUnit\Framework\TestCase;

use function Infinito\Magento\Smtp\converge;

require_once dirname(__DIR__, 6) . '/roles/web-app-magento/files/php/smtp.php';

final class MagentoFakeConfig implements Config
{
    public array $saved = [];

    public array $deleted = [];

    public int $cleaned = 0;

    public bool $cacheFails = false;

    /**
     * @param array<string, string> $rows default-scope core_config_data rows keyed by path
     */
    public function __construct(public array $rows = [])
    {
    }

    public function stored(string $path): ?string
    {
        return $this->rows[$path] ?? null;
    }

    public function save(string $path, string $value): void
    {
        $this->saved[] = $path;
        $this->rows[$path] = $value;
    }

    public function delete(string $path): void
    {
        $this->deleted[] = $path;
        unset($this->rows[$path]);
    }

    public function encrypt(string $value): string
    {
        return 'encrypted:' . $value;
    }

    public function decrypt(string $value): string
    {
        return substr($value, strlen('encrypted:'));
    }

    public function cleanCache(): void
    {
        if ($this->cacheFails) {
            throw new RuntimeException('cache backend unreachable');
        }
        $this->cleaned++;
    }
}

final class SmtpTest extends TestCase
{
    private const RELAY = [
        'SMTP_HOST' => 'mail.example.org',
        'SMTP_PORT' => '465',
        'SMTP_USER' => 'no-reply@example.org',
        'SMTP_PASSWORD' => 'relay-secret',
        'SMTP_AUTH' => 'login',
        'SMTP_SSL' => 'ssl',
        'SMTP_FROM' => 'no-reply@example.org',
    ];

    public function testARelayIsWrittenWithTheEncryptedPassword(): void
    {
        $config = new MagentoFakeConfig();

        self::assertTrue(converge($config, self::RELAY));
        self::assertSame('mail.example.org', $config->rows['system/smtp/host']);
        self::assertSame('encrypted:relay-secret', $config->rows['system/smtp/password']);
        self::assertSame('no-reply@example.org', $config->rows['trans_email/ident_sales/email']);
    }

    public function testASecondRunWritesNothing(): void
    {
        $config = new MagentoFakeConfig();
        converge($config, self::RELAY);
        $config->saved = [];

        self::assertFalse(converge($config, self::RELAY));
        self::assertSame([], $config->saved);
    }

    public function testARetryAfterAFailedCacheCleanStillCleansTheConfigCache(): void
    {
        $config = new MagentoFakeConfig();
        $config->cacheFails = true;
        try {
            converge($config, self::RELAY);
            self::fail('the failing cache clean must abort the run');
        } catch (RuntimeException) {
        }
        $config->cacheFails = false;

        self::assertFalse(converge($config, self::RELAY));
        self::assertSame(1, $config->cleaned, 'the rows already match, yet Magento still serves the cached configuration of before the first run');
    }

    public function testAnEmptyHostWithdrawsEveryOwnedRow(): void
    {
        $config = new MagentoFakeConfig();
        converge($config, self::RELAY);

        self::assertTrue(converge($config, ['SMTP_HOST' => '']));
        self::assertSame([], $config->rows);
    }
}
