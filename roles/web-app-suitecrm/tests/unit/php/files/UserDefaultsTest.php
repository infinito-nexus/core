<?php

declare(strict_types=1);

namespace {
    final class Configurator
    {
        public static array $stored = [];

        public static bool $readOnly = false;

        public array $config;

        public function __construct()
        {
            $this->config = self::$stored;
        }

        public function handleOverride(): void
        {
            if (!self::$readOnly) {
                self::$stored = $this->config;
            }
        }

        public function readOverride(): array
        {
            return self::$stored;
        }
    }
}

namespace Infinito\Tests\SuiteCrm {

    use Configurator;
    use PHPUnit\Framework\TestCase;

    use function Infinito\SuiteCrm\UserDefaults\ensure;

    require_once dirname(__DIR__, 6) . '/roles/web-app-suitecrm/files/php/user_defaults.php';

    final class UserDefaultsTest extends TestCase
    {
        protected function setUp(): void
        {
            Configurator::$stored = ['site_url' => 'kept'];
            Configurator::$readOnly = false;
        }

        public function testAnAccountWithoutPreferencesGetsAFinishedWizardAndASecondRunChangesNothing(): void
        {
            [$code, $line] = ensure('Europe/Berlin');

            self::assertSame(0, $code);
            self::assertStringStartsWith('[CHANGED]', $line);
            $stored = Configurator::$stored;
            self::assertNotEmpty($stored['default_ut']);
            self::assertSame('Europe/Berlin', $stored['default_timezone']);
            self::assertSame('kept', $stored['site_url']);

            [$code, $line] = ensure('Europe/Berlin');

            self::assertSame(0, $code);
            self::assertStringStartsWith('[UNCHANGED]', $line);
            self::assertSame($stored, Configurator::$stored);
        }

        public function testAnotherTimeZoneOfTheHostIsTakenOver(): void
        {
            ensure('Europe/Berlin');

            [, $line] = ensure('UTC');

            self::assertStringStartsWith('[CHANGED]', $line);
            self::assertSame('UTC', Configurator::$stored['default_timezone']);
        }

        public function testAnUnknownTimeZoneIsRefusedBeforeAnythingIsWritten(): void
        {
            [$code, $line] = ensure('Mars/Base');

            self::assertSame(1, $code);
            self::assertStringStartsWith('[FAIL]', $line);
            self::assertSame(['site_url' => 'kept'], Configurator::$stored);
        }

        public function testDefaultsThatDoNotStayFail(): void
        {
            Configurator::$readOnly = true;

            [$code, $line] = ensure('UTC');

            self::assertSame(1, $code);
            self::assertStringStartsWith('[FAIL]', $line);
        }
    }
}
