<?php

declare(strict_types=1);

namespace {
    final class LogicHook
    {
        public static array $stored = [];

        public static bool $readOnly = false;

        public function loadHooks(string $module): array
        {
            return self::$stored[$module] ?? [];
        }
    }

    function check_logic_hook_file(string $module, string $event, array $entry): void
    {
        if (!LogicHook::$readOnly) {
            LogicHook::$stored[$module][$event][] = $entry;
        }
    }
}

namespace Infinito\Tests\SuiteCrm {

    use LogicHook;
    use PHPUnit\Framework\TestCase;

    use function Infinito\SuiteCrm\SigninLogHooks\ensure;

    require_once __DIR__ . '/iam/framework.php';
    require_once dirname(__DIR__, 6) . '/roles/web-app-suitecrm/files/php/iam/signin_log.php';
    require_once dirname(__DIR__, 6) . '/roles/web-app-suitecrm/files/php/signin_log_hooks.php';

    final class SigninLogHooksTest extends TestCase
    {
        private const OWN = [1, 'Hook of another module', 'custom/made_up.php', 'MadeUp', 'afterLogin'];

        protected function setUp(): void
        {
            LogicHook::$stored = ['Users' => ['after_login' => [self::OWN]]];
            LogicHook::$readOnly = false;
        }

        public function testTheHooksJoinTheOnesSuiteCrmKeepsAndASecondRunAddsNone(): void
        {
            [$code, $line] = ensure();

            self::assertSame(0, $code);
            self::assertStringStartsWith('[CHANGED]', $line);
            $stored = LogicHook::$stored;
            self::assertSame(self::OWN, $stored['Users']['after_login'][0]);
            self::assertCount(2, $stored['Users']['after_login']);

            [$code, $line] = ensure();

            self::assertSame(0, $code);
            self::assertStringStartsWith('[UNCHANGED]', $line);
            self::assertSame($stored, LogicHook::$stored);
        }

        public function testEveryRegisteredMethodExistsInTheLog(): void
        {
            LogicHook::$stored = [];

            ensure();

            $entries = array_merge(...array_map(static fn (array $events): array => array_merge(...array_values($events)), array_values(LogicHook::$stored)));
            self::assertNotEmpty($entries);
            foreach ($entries as [, , , $class, $method]) {
                self::assertTrue(method_exists($class, $method), "{$class}::{$method}");
            }
        }

        public function testAHookThatDoesNotStayRegisteredFails(): void
        {
            LogicHook::$readOnly = true;

            [$code, $line] = ensure();

            self::assertSame(1, $code);
            self::assertStringStartsWith('[FAIL]', $line);
        }
    }
}
