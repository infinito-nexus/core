<?php

declare(strict_types=1);

namespace App\Extension\Iam\backend\Security {
    function translate(string $label, string $module): string
    {
        return "{$module}: {$label}";
    }
}

namespace {

    use App\Extension\Iam\backend\Security\SigninLog;
    use PHPUnit\Framework\Attributes\DataProvider;
    use PHPUnit\Framework\Attributes\PreserveGlobalState;
    use PHPUnit\Framework\Attributes\RunTestsInSeparateProcesses;
    use PHPUnit\Framework\TestCase;
    use Scheb\TwoFactorBundle\Security\Authentication\Token\TwoFactorTokenInterface;
    use Scheb\TwoFactorBundle\Security\Http\Authenticator\Passport\Credentials\TwoFactorCodeCredentials;
    use Slim\Http\Request;
    use Symfony\Component\HttpKernel\KernelEvents;
    use Symfony\Component\Security\Http\Authenticator\Passport\Badge\UserBadge;
    use Symfony\Component\Security\Http\Authenticator\Passport\Passport;
    use Symfony\Component\Security\Http\Event\LoginFailureEvent;
    use Symfony\Component\Security\Http\Event\LoginSuccessEvent;

    require_once __DIR__ . '/framework.php';
    require_once dirname(__DIR__, 7) . '/roles/web-app-suitecrm/files/php/iam/signin_log.php';

    final class SigninLogPhpStreams
    {
        public static string $errors = '';

        public static ?\Throwable $error = null;

        public $context;

        public function stream_open(string $path): bool
        {
            return $path === 'php://stderr';
        }

        public function stream_write(string $data): int
        {
            if (self::$error !== null) {
                throw self::$error;
            }
            self::$errors .= $data;

            return strlen($data);
        }
    }

    #[RunTestsInSeparateProcesses]
    #[PreserveGlobalState(false)]
    final class SigninLogTest extends TestCase
    {
        private const PROXY = '172.18.0.5';

        private const VISITOR = '203.0.113.7';

        private const FIELD_MAX_BYTES = 256;

        private const PRIORITY_OF_THE_FIREWALL = 1;

        private string $stream;

        private SigninLog $log;

        protected function setUp(): void
        {
            putenv('AUTH_TYPE=native');
            putenv('TRUSTED_PROXIES=127.0.0.1,172.18.0.0/16');
            putenv('SUITECRM_SIGNIN_LOG_FIELD_MAX_BYTES=' . self::FIELD_MAX_BYTES);
            $_SERVER['REMOTE_ADDR'] = self::PROXY;
            $_SERVER['HTTP_X_FORWARDED_FOR'] = self::VISITOR;
            $_SERVER['SCRIPT_NAME'] = '/legacy/index.php';
            $_SERVER['REQUEST_URI'] = '/legacy/index.php';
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

        private static function line(string $result, string $way, string $account, string $address = self::VISITOR): string
        {
            return "signin result={$result} way={$way} account=\"{$account}\" address=\"{$address}\"\n";
        }

        private static function passport(string $account, object ...$badges): Passport
        {
            return new Passport([new UserBadge($account), ...$badges]);
        }

        /**
         * @param callable|null $other listener of the app or of Symfony; the event ends there when it returns false
         * @param int $priorityOfOther priority of that listener
         */
        private function dispatch(string $name, ?object $event = null, ?callable $other = null, int $priorityOfOther = 0): void
        {
            $subscribed = SigninLog::getSubscribedEvents()[$name] ?? [];
            $calls = [[$other ?? static fn () => null, $priorityOfOther]];
            foreach (is_string($subscribed) ? [[$subscribed, 0]] : $subscribed as [$method, $priority]) {
                $calls[] = [[$this->log, $method], $priority];
            }
            usort($calls, static fn (array $a, array $b): int => $b[1] <=> $a[1]);
            foreach ($calls as [$call]) {
                if ($call($event) === false) {
                    return;
                }
            }
        }

        private function fail401(string $account): string
        {
            $this->dispatch(LoginFailureEvent::class, new LoginFailureEvent(self::passport($account)));

            return $this->written();
        }

        public function testAWrongPasswordLeavesOneLineWithTheAccountAndTheAddress(): void
        {
            self::assertSame(self::line('failed', 'password', 'alice'), $this->fail401('alice'));
        }

        public static function ways(): iterable
        {
            yield 'native form of the shell' => ['native', 'main', [], 'password'];
            yield 'directory' => ['ldap', 'main', [], 'ldap'];
            yield 'identity provider' => ['saml', 'main', [], 'saml'];
            yield 'break-glass form beside the identity provider' => ['saml', 'auth', [], 'password'];
            yield 'second factor beside the directory' => ['ldap', 'main', [new TwoFactorCodeCredentials()], 'otp'];
        }

        #[DataProvider('ways')]
        public function testTheLineNamesTheWayIn(string $authType, string $firewall, array $badges, string $way): void
        {
            putenv("AUTH_TYPE={$authType}");
            $passport = self::passport('alice', ...$badges);

            $this->dispatch(LoginFailureEvent::class, new LoginFailureEvent($passport, $firewall));
            $this->dispatch(LoginSuccessEvent::class, new LoginSuccessEvent($passport, $firewall));

            self::assertSame(self::line('failed', $way, 'alice') . self::line('ok', $way, 'alice'), $this->written());
        }

        public function testAFailureBeforeThePassportTakesTheAccountFromTheRequest(): void
        {
            $this->dispatch(LoginFailureEvent::class, new LoginFailureEvent(null, 'main', '{"username":"alice","password":"wrong"}'));
            $this->dispatch(LoginFailureEvent::class, new LoginFailureEvent(null, 'main', 'SAMLResponse=forged'));

            self::assertSame(self::line('failed', 'password', 'alice') . self::line('failed', 'password', ''), $this->written());
        }

        public function testARightPasswordWithAPendingSecondFactorIsNoSignInYet(): void
        {
            $pending = new class implements TwoFactorTokenInterface {
            };

            $this->dispatch(LoginSuccessEvent::class, new LoginSuccessEvent(self::passport('alice'), 'main', $pending));
            $this->dispatch(KernelEvents::EXCEPTION);

            self::assertSame('', $this->written());
        }

        public function testARefusalAfterTheRightPasswordIsAFailedSignIn(): void
        {
            $refuse = static fn () => throw new RuntimeException('inactive employee');
            try {
                $this->dispatch(LoginSuccessEvent::class, new LoginSuccessEvent(self::passport('alice')), $refuse);
                self::fail('the listener of the app must refuse');
            } catch (RuntimeException) {
                $firewallSendsTheVisitorToTheSignIn = static fn (): bool => false;
                $this->dispatch(KernelEvents::EXCEPTION, null, $firewallSendsTheVisitorToTheSignIn, self::PRIORITY_OF_THE_FIREWALL);
            }

            self::assertSame(self::line('failed', 'password', 'alice'), $this->written());

            $this->dispatch(KernelEvents::EXCEPTION);
            self::assertSame(self::line('failed', 'password', 'alice'), $this->written(), 'a later error repeats no line');
        }

        public function testAnErrorAfterASignInAddsNoLine(): void
        {
            $this->dispatch(LoginSuccessEvent::class, new LoginSuccessEvent(self::passport('alice')));
            $this->dispatch(KernelEvents::EXCEPTION);

            self::assertSame(self::line('ok', 'password', 'alice'), $this->written());
        }

        public function testALogThatRaisesStopsNoSignIn(): void
        {
            $log = new SigninLog();
            $attempts = [
                'refused' => static fn () => $log->onLoginFailure(new LoginFailureEvent(self::passport('alice'))),
                'accepted' => static fn () => $log->onLoginSuccess(new LoginSuccessEvent(self::passport('alice'))),
                'refused by a later listener' => static function () use ($log): void {
                    $log->onAccepted(new LoginSuccessEvent(self::passport('alice')));
                    $log->onException();
                },
                'legacy form or web service' => static function () use ($log): void {
                    $log->legacyAttempt();
                    $log->legacyFailure();
                    $log->legacyFinish();
                },
            ];
            ini_set('error_log', $this->stream);
            SigninLogPhpStreams::$error = new RuntimeException('made-up-secret');

            foreach ($attempts as $name => $attempt) {
                file_put_contents($this->stream, '');
                stream_wrapper_unregister('php');
                stream_wrapper_register('php', SigninLogPhpStreams::class);
                try {
                    $attempt();
                } finally {
                    stream_wrapper_restore('php');
                }

                self::assertMatchesRegularExpression('/^\[[^\]]+\] the sign-in log failed: RuntimeException in \w+\.php, line \d+\n$/', $this->written(), $name);
            }
        }

        public function testAnAccountCannotForgeASecondLineOrField(): void
        {
            $forged = "alice\" address=\"192.0.2.1\"\r\nsignin result=ok way=password account=\"root\u{85}\u{2028}\x7f";

            $written = $this->fail401($forged);

            self::assertSame(1, substr_count($written, "\n"));
            self::assertMatchesRegularExpression('/^[\x20-\x7e]+\n$/', $written);
            self::assertSame(1, preg_match('/account=("(?:[^"\\\\]|\\\\.)*") address="203\.0\.113\.7"\n$/', $written, $field));
            self::assertSame($forged, json_decode($field[1]));
        }

        public static function longAccounts(): iterable
        {
            yield 'letters' => [str_repeat('a', 20000), self::FIELD_MAX_BYTES];
            yield 'line breaks' => [str_repeat("\n", 20000), 0];
            yield 'quotes behind one letter' => ['a' . str_repeat('"', 20000), self::FIELD_MAX_BYTES - 1];
            yield 'backslashes behind one letter' => ['a' . str_repeat('\\', 20000), self::FIELD_MAX_BYTES - 1];
            yield 'two byte letters' => [str_repeat("\u{e9}", 20000), 252];
            yield 'surrogate pairs' => [str_repeat("\u{1f600}", 20000), 252];
            yield 'surrogate pairs behind six letters' => ['abcdef' . str_repeat("\u{1f600}", 20000), 246];
            yield 'raw bytes' => [str_repeat("\xff", 9000), self::FIELD_MAX_BYTES];
        }

        #[DataProvider('longAccounts')]
        public function testALongAccountIsCutBetweenTwoCharacters(string $account, int $bytes): void
        {
            $written = $this->fail401($account);

            self::assertSame(1, preg_match('/account=("(.*)") address="203\.0\.113\.7"\n$/', $written, $field));
            self::assertSame($bytes, strlen($field[2]));
            self::assertIsString(json_decode($field[1]), 'a cut through an escape breaks the field');
            self::assertStringNotContainsString("\u{fffd}", json_decode($field[1]));
        }

        public static function paddings(): iterable
        {
            yield 'control character' => ["\x01"];
            yield 'delete character' => ["\x7f"];
            yield 'zero width space' => ["\u{200b}"];
            yield 'mark' => ["\u{301}"];
            yield 'sign' => ["\u{6de}"];
            yield 'ligature of two marks' => ["\u{fc5e}"];
            yield 'connected ligature of two marks' => ["\u{fcf4}"];
            yield 'mark that stands alone' => ["\u{fe73}"];
            yield 'narrow voice mark' => ["\u{ff9f}"];
            yield 'space' => [' '];
        }

        public function testAShortAccountWhoseEscapesDoNotFitIsCleanedToo(): void
        {
            self::assertSame(self::line('failed', 'password', 'alice'), $this->fail401(str_repeat("\x01", 43) . 'alice'));
        }

        #[DataProvider('paddings')]
        public function testPaddingTheAppIgnoresDoesNotPushTheAccountOut(string $padding): void
        {
            $written = $this->fail401(str_repeat($padding, 43) . 'alice example' . str_repeat($padding, 20000));

            self::assertSame(self::line('failed', 'password', 'alice example'), $written);
        }

        public static function addresses(): iterable
        {
            yield 'the hop the proxy saw, not the one the visitor claims' => [self::PROXY, '192.0.2.1, ' . self::VISITOR, self::VISITOR];
            yield 'IPv6' => [self::PROXY, '2001:db8::7', '2001:db8::7'];
            yield 'direct visitor whose header does not count' => ['192.0.2.9', self::VISITOR, '192.0.2.9'];
            yield 'no header' => [self::PROXY, '', self::PROXY];
            yield 'forged line' => [self::PROXY, "192.0.2.1\"\nsignin result=ok", 'invalid'];
            yield 'raw bytes' => [self::PROXY, str_repeat("\xff", 9000), 'invalid'];
        }

        #[DataProvider('addresses')]
        public function testOnlyAnAddressReachesTheLine(string $remote, string $forwarded, string $address): void
        {
            $_SERVER['REMOTE_ADDR'] = $remote;
            $_SERVER['HTTP_X_FORWARDED_FOR'] = $forwarded;

            self::assertSame(self::line('failed', 'password', 'alice', $address), $this->fail401('alice'));
        }

        public static function legacyScripts(): iterable
        {
            yield 'form' => ['/legacy/index.php', 'legacy'];
            yield 'form behind the front controller' => ['/index.php', 'legacy'];
            yield 'API with its own front controller' => ['/legacy/Api/index.php', 'api'];
            yield 'REST' => ['/legacy/service/v4_1/rest.php', 'api'];
            yield 'SOAP' => ['/legacy/soap.php', 'api'];
        }

        #[DataProvider('legacyScripts')]
        public function testALegacySignInLeavesOneLine(string $script, string $way): void
        {
            $_SERVER['SCRIPT_NAME'] = $script;

            $this->log->legacyAttempt();
            $_SESSION['login_user_name'] = 'alice';
            $this->log->legacyFailure();
            $this->log->legacyFinish();
            $this->log->legacyFinish();

            $this->log->legacyAttempt();
            $GLOBALS['current_user'] = (object) ['user_name' => 'bruno'];
            $this->log->legacySuccess();
            $this->log->legacyFinish();

            self::assertSame(self::line('failed', $way, 'alice') . self::line('ok', $way, 'bruno'), $this->written());
        }

        private static function account(array $row, string $emailedCode = '0'): object
        {
            return (object) ['user_name' => 'bruno', 'factor_auth' => $emailedCode, 'fetched_row' => $row];
        }

        /**
         * @param ?object $account the user of a right password; null for a wrong one
         */
        private function legacySignIn(?object $account, bool $loaded = true): bool
        {
            unset($GLOBALS['login_error']);
            $_REQUEST['user_name'] = 'Bruno';
            $this->log->legacyAttempt();
            if ($account === null) {
                $_SESSION = ['login_user_name' => 'Bruno', 'login_password' => 'made-up', 'login_error' => 'Users: ERR_INVALID_PASSWORD', 'waiting_error' => '', 'hasExpiredPassword' => '0'] + $_SESSION;
                $this->log->legacyFailure();

                return false;
            }
            $GLOBALS['current_user'] = $account;
            if ($loaded) {
                $this->log->legacyAccount($account);
            }
            unset($_SESSION['login_user_name'], $_SESSION['login_password'], $_SESSION['login_error']);
            $_SESSION = ['authenticated_user_id' => 'id-of-bruno', 'authenticated_user_language' => 'en_us', 'hasExpiredPassword' => '1'] + $_SESSION;
            if (!empty($GLOBALS['login_error'])) {
                unset($_SESSION['authenticated_user_id']);

                return false;
            }
            $this->log->legacySuccess();

            return true;
        }

        private static function refusal(string $way, string $account, string $reason): string
        {
            return rtrim(self::line('failed', $way, $account)) . " reason={$reason}\n";
        }

        public static function refusedLegacySignIns(): iterable
        {
            $form = ['/legacy/index.php', 'legacy'];
            $service = ['/legacy/service/v4_1/rest.php', 'api'];
            $plain = ['is_totp_enabled' => null];
            $app = ['is_totp_enabled' => '1'];
            foreach (['form' => $form, 'web service' => $service] as $name => $entry) {
                yield "{$name} beside the identity provider" => [...$entry, 'AUTH_TYPE=saml', $plain, 'method'];
                yield "{$name} beside the directory" => [...$entry, 'AUTH_TYPE=ldap', $plain, 'method'];
                yield "{$name} without any method" => [...$entry, 'AUTH_TYPE', $plain, 'method'];
                yield "{$name} for an account with the authenticator app" => [...$entry, 'AUTH_TYPE=native', $app, 'factor'];
                yield "{$name} for an account nobody could check" => [...$entry, 'AUTH_TYPE=native', [], 'check'];
            }
        }

        #[DataProvider('refusedLegacySignIns')]
        public function testALegacyWayThatIsClosedAnswersLikeAWrongPassword(string $script, string $way, string $method, array $row, string $reason): void
        {
            $_SERVER['SCRIPT_NAME'] = $script;
            putenv($method);
            $before = ['loginAttempts' => 1, 'login_error' => 'the error of an earlier attempt'];

            $_SESSION = $before;
            self::assertFalse($this->legacySignIn(null));
            $this->log->legacyFinish();
            $answer = $_SESSION;
            file_put_contents($this->stream, '');
            $_SESSION = $before;
            self::assertFalse($this->legacySignIn(self::account($row)));
            $this->log->legacyFinish();

            self::assertEquals($answer, $_SESSION);
            self::assertArrayNotHasKey('authenticated_user_id', $_SESSION);
            self::assertArrayNotHasKey('login_password', $_SESSION);
            self::assertSame(self::refusal($way, 'bruno', $reason), $this->written());
        }

        public function testALegacySignInWhoseAccountTheLogNeverSawIsRefused(): void
        {
            self::assertFalse($this->legacySignIn(self::account(['is_totp_enabled' => '0']), false));
            $this->log->legacyFinish();

            self::assertSame(self::refusal('legacy', '', 'check'), $this->written());
        }

        #[DataProvider('legacyScripts')]
        public function testTheLegacyWaysStayOpenForAPasswordOfTheNativeMethod(string $script, string $way): void
        {
            $_SERVER['SCRIPT_NAME'] = $script;

            self::assertTrue($this->legacySignIn(self::account(['is_totp_enabled' => '0'])));
            $this->log->legacyFinish();

            self::assertSame('id-of-bruno', $_SESSION['authenticated_user_id']);
            self::assertSame(self::line('ok', $way, 'bruno'), $this->written());
        }

        public function testASecondTryWithTheSamePasswordKeepsTheReasonOfTheFirst(): void
        {
            $_SERVER['SCRIPT_NAME'] = '/legacy/soap.php';

            $this->legacySignIn(self::account(['is_totp_enabled' => '1']));
            $this->legacySignIn(null);
            $this->log->legacyFailure();
            $this->log->legacyFinish();

            self::assertSame(self::refusal('api', 'Bruno', 'factor'), $this->written());
        }

        #[DataProvider('methodsBesideTheNativeOne')]
        public function testASessionThatBeganAtAnotherWayOpensTheLegacyPages(string $method): void
        {
            putenv($method);
            $_SESSION = ['authenticated_user_id' => 'id-of-bruno'];
            $GLOBALS['current_user'] = self::account(['is_totp_enabled' => '1']);

            $this->log->legacyAccount($GLOBALS['current_user']);
            $this->log->legacyFinish();

            self::assertArrayNotHasKey('login_error', $GLOBALS);
            self::assertSame(['authenticated_user_id' => 'id-of-bruno'], $_SESSION);
            self::assertSame('', $this->written());
        }

        #[DataProvider('methodsBesideTheNativeOne')]
        public function testTheTokenRequestOfAnotherAppStaysOpen(string $method): void
        {
            putenv($method);
            $_SERVER['SCRIPT_NAME'] = '/legacy/Api/index.php';
            $_SERVER['REQUEST_URI'] = '/legacy/Api/access_token';
            Request::$parsedBody = ['grant_type' => 'password', 'username' => 'bruno'];
            $GLOBALS['responseHeaders'] = ['Content-Type: application/json'];
            $account = self::account(['is_totp_enabled' => '1']);

            $this->log->legacyAccount($account);
            http_response_code(200);
            $this->log->legacyFinish();

            self::assertEquals(self::account(['is_totp_enabled' => '1']), $account);
            self::assertSame(self::line('ok', 'oauth', 'bruno'), $this->written());
        }

        public static function methodsBesideTheNativeOne(): iterable
        {
            yield 'identity provider' => ['AUTH_TYPE=saml'];
            yield 'directory' => ['AUTH_TYPE=ldap'];
            yield 'native' => ['AUTH_TYPE=native'];
        }

        public static function deprecatedSoapCalls(): iterable
        {
            $plain = ['is_totp_enabled' => '0'];
            yield 'identity provider' => ['AUTH_TYPE=saml', self::account($plain), true, false, 'method'];
            yield 'directory' => ['AUTH_TYPE=ldap', self::account($plain), false, false, 'method'];
            yield 'authenticator app' => ['AUTH_TYPE=native', self::account(['is_totp_enabled' => '1']), true, false, 'factor'];
            yield 'account nobody could check' => ['AUTH_TYPE=native', self::account([]), false, false, 'check'];
            yield 'mailed code' => ['AUTH_TYPE=native', self::account($plain, '1'), false, false, ''];
            yield 'mailed code an administrator waives' => ['AUTH_TYPE=native', self::account($plain, '1'), true, true, null];
            yield 'native password' => ['AUTH_TYPE=native', self::account($plain), false, true, null];
        }

        #[DataProvider('deprecatedSoapCalls')]
        public function testADeprecatedSoapCallFollowsTheSameRule(string $method, object $account, bool $waived, bool $open, ?string $reason): void
        {
            require_once __DIR__ . '/soap.php';
            putenv($method);
            $_SERVER['SCRIPT_NAME'] = '/legacy/soap.php';
            $GLOBALS['sugar_config'] = ['allow_insecure_api_auth' => $waived];
            SugarConfig::getInstance()->get('allow_insecure_api_auth');

            self::assertSame($open, validate_user($this->log, $account));
            $this->log->legacyFinish();

            $line = $reason === '' ? self::line('failed', 'api', 'bruno') : self::refusal('api', 'bruno', (string) $reason);
            self::assertSame($reason === null ? '' : $line, $this->written());
        }

        public function testALegacySignInTheApiTakesBackIsAFailedOne(): void
        {
            $_SERVER['SCRIPT_NAME'] = '/legacy/service/v4_1/rest.php';
            $GLOBALS['current_user'] = (object) ['user_name' => 'bruno'];

            $this->log->legacyAttempt();
            $this->log->legacySuccess();
            $this->log->legacyFailure();
            $this->log->legacyFinish();

            self::assertSame(self::line('failed', 'api', 'bruno'), $this->written());
        }

        public function testALegacyRequestWithoutASignInLeavesNoLine(): void
        {
            $this->log->legacyFailure();
            $this->log->legacyFinish();

            self::assertSame('', $this->written());
        }

        public function testTheLegacySecondFactorDecidesTheSignIn(): void
        {
            $GLOBALS['current_user'] = (object) ['user_name' => 'bruno', 'factor_auth' => '1'];

            $this->log->legacyAttempt();
            $this->log->legacySuccess();
            $this->log->legacyFinish();
            self::assertSame('', $this->written());

            $_REQUEST['factor_token'] = '12345';
            $this->log->legacyFinish();
            $_SESSION['user_factor_authenticated'] = true;
            $_SESSION['factor_token'] = 'the code of the mail';
            $this->log->legacyFinish();
            $_REQUEST['factor_token'] = 'the code of the mail';
            $this->log->legacyFinish();

            self::assertSame(self::line('failed', 'otp', 'bruno') . self::line('ok', 'otp', 'bruno'), $this->written());
        }

        public function testAMailedCodeCountsBehindTheFrontControllerToo(): void
        {
            $_SERVER['SCRIPT_NAME'] = '/index.php';
            $GLOBALS['current_user'] = (object) ['user_name' => 'bruno', 'factor_auth' => '1'];

            $this->log->legacyFinish();
            self::assertSame('', $this->written());

            $_REQUEST['factor_token'] = '12345';
            $this->log->legacyFinish();

            self::assertSame(self::line('failed', 'otp', 'bruno'), $this->written());
        }

        public function testACodeOfAnAccountWithoutASecondFactorIsNoSignIn(): void
        {
            $GLOBALS['current_user'] = (object) ['user_name' => 'alice', 'factor_auth' => '0'];
            $_REQUEST['factor_token'] = '12345';

            $this->log->legacyFinish();

            self::assertSame('', $this->written());
        }

        public static function tokenAnswers(): iterable
        {
            $json = 'application/json; charset=UTF-8';
            yield 'issued token' => ['/legacy/Api/index.php', 200, $json, 'ok', 'alice'];
            yield 'wrong password' => ['/legacy/Api/index.php', 500, $json, 'failed', 'alice'];
            yield 'wrong client' => ['/legacy/Api/index.php', 401, $json, 'failed', 'machine'];
            yield 'list of the allowed methods' => ['/legacy/Api/index.php', 200, 'text/plain', null];
            yield 'wrong method' => ['/legacy/Api/index.php', 405, 'text/html', null];
            yield 'the same path behind another script' => ['/legacy/index.php', 404, 'text/html', null];
        }

        #[DataProvider('tokenAnswers')]
        public function testATokenRequestCountsByItsAnswer(string $script, int $status, string $type, ?string $result, string $account = ''): void
        {
            $_SERVER['SCRIPT_NAME'] = $script;
            $_SERVER['REQUEST_URI'] = '/legacy/Api/access_token?x=/y';
            Request::$parsedBody = ['grant_type' => 'password', 'username' => 'alice', 'client_id' => 'machine'];
            $GLOBALS['responseHeaders'] = ["Content-Type: {$type}"];
            http_response_code($status);

            $this->log->legacyFinish();

            self::assertSame($result === null ? '' : self::line($result, 'oauth', $account), $this->written());
        }

        public function testARefusedApiCallThatAsksForNoTokenIsNoSignIn(): void
        {
            $_SERVER['SCRIPT_NAME'] = '/legacy/Api/index.php';
            $_SERVER['REQUEST_URI'] = '/legacy/Api/V8/meta/modules?next=/access_token';
            http_response_code(401);

            $this->log->legacyFinish();

            self::assertSame('', $this->written());
        }

        public static function tokenBodies(): iterable
        {
            yield 'password' => [['grant_type' => 'password', 'client_id' => 'machine', 'username' => 'alice'], 'alice'];
            yield 'password as an object, the answer for XML' => [(object) ['grant_type' => 'password', 'username' => 'alice'], 'alice'];
            yield 'password without a name' => [['grant_type' => 'password', 'client_id' => 'machine'], ''];
            yield 'client credentials' => [['grant_type' => 'client_credentials', 'client_id' => 'machine', 'username' => 'decoy'], 'machine'];
            yield 'client in the header' => [['grant_type' => 'client_credentials'], 'header-client'];
            yield 'body nobody can read' => [null, 'header-client'];
        }

        #[DataProvider('tokenBodies')]
        public function testTheErrorStreamGetsTheAccountTheTokenServerReads(mixed $body, string $account): void
        {
            $_SERVER['SCRIPT_NAME'] = '/legacy/Api/index.php';
            $_SERVER['REQUEST_URI'] = '/legacy/Api/access_token';
            $_SERVER['PHP_AUTH_USER'] = 'header-client';
            http_response_code(400);
            Request::$parsedBody = $body;

            stream_wrapper_unregister('php');
            stream_wrapper_register('php', SigninLogPhpStreams::class);
            try {
                (new SigninLog())->legacyFinish();
            } finally {
                stream_wrapper_restore('php');
            }

            self::assertSame(self::line('failed', 'oauth', $account), SigninLogPhpStreams::$errors);
            self::assertSame($_SERVER, Request::$environment->items);
        }
    }
}
