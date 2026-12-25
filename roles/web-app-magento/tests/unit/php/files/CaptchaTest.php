<?php

declare(strict_types=1);

use Infinito\Magento\Captcha\Config;
use PHPUnit\Framework\TestCase;

use function Infinito\Magento\Captcha\converge;
use function Infinito\Magento\Captcha\forms;

require_once dirname(__DIR__, 6) . '/roles/web-app-magento/files/php/captcha.php';

final class CaptchaFakeConfig implements Config
{
    public array $saved = [];

    public int $cleaned = 0;

    /**
     * @param string $value the effective admin/captcha/forms value
     */
    public function __construct(public string $value)
    {
    }

    public function forms(): string
    {
        return $this->value;
    }

    public function save(string $forms): void
    {
        $this->saved[] = $forms;
        $this->value = $forms;
    }

    public function cleanCache(): void
    {
        $this->cleaned++;
    }
}

final class CaptchaTest extends TestCase
{
    public function testSsoDropsOnlyTheForgotPasswordForm(): void
    {
        self::assertSame('backend_login', forms('backend_forgotpassword,backend_login', true));
        self::assertSame('', forms('backend_forgotpassword', true));
    }

    public function testWithoutSsoAListedForgotPasswordFormStaysAsItIs(): void
    {
        self::assertSame('backend_forgotpassword,backend_login', forms('backend_forgotpassword,backend_login', false));
    }

    public function testWithoutSsoTheForgotPasswordFormReturns(): void
    {
        self::assertSame('backend_login,backend_forgotpassword', forms('backend_login', false));
        self::assertSame('backend_forgotpassword', forms('', false));
    }

    public function testASecondRunWritesNothing(): void
    {
        $config = new CaptchaFakeConfig('backend_forgotpassword,backend_login');

        self::assertTrue(converge($config, true));
        self::assertFalse(converge($config, true));
        self::assertSame(['backend_login'], $config->saved);
        self::assertSame(1, $config->cleaned);
    }

    public function testDisablingSsoRestoresTheForgotPasswordForm(): void
    {
        $config = new CaptchaFakeConfig('backend_forgotpassword,backend_login');
        converge($config, true);

        self::assertTrue(converge($config, false));
        self::assertSame('backend_login,backend_forgotpassword', $config->value);
    }
}
