<?php

/**
 * Env of the container, from templates/env.j2:
 *   AUTH_TYPE                             sign-in method of the main firewall: native, ldap or saml; the legacy form, web services and calendar take a password with native alone
 *   TRUSTED_PROXIES                       comma list of the networks whose X-Forwarded-For header counts
 *   SUITECRM_SIGNIN_LOG_FIELD_MAX_BYTES   maximum bytes of the account in a line, counted after the escaping
 */

declare(strict_types=1);

namespace App\Extension\Iam\backend\Security;

use Scheb\TwoFactorBundle\Security\Authentication\Token\TwoFactorTokenInterface;
use Scheb\TwoFactorBundle\Security\Http\Authenticator\Passport\Credentials\TwoFactorCodeCredentials;
use Slim\Http\Environment;
use Slim\Http\Request;
use Symfony\Component\EventDispatcher\EventSubscriberInterface;
use Symfony\Component\HttpFoundation\IpUtils;
use Symfony\Component\HttpKernel\KernelEvents;
use Symfony\Component\Security\Http\Authenticator\Passport\Badge\UserBadge;
use Symfony\Component\Security\Http\Authenticator\Passport\Passport;
use Symfony\Component\Security\Http\Event\LoginFailureEvent;
use Symfony\Component\Security\Http\Event\LoginSuccessEvent;

final class SigninLog implements EventSubscriberInterface
{
    private const WAYS = ['native' => 'password', 'ldap' => 'ldap', 'saml' => 'saml'];

    private const WHOLE_CHARACTERS = '/^(?:[^\\\\]|\\\\[^u]|\\\\u(?!d[89ab])[0-9a-f]{4}|\\\\ud[89ab][0-9a-f]{2}\\\\u[0-9a-f]{4})*+/';

    private const SKIPPED = '/[\p{C}\p{M}\x{6de}\x{fc5e}-\x{fc63}\x{fcf2}-\x{fcf4}\x{fe70}-\x{fe7f}\x{ff9e}\x{ff9f}]+/u';

    private ?LoginSuccessEvent $accepted = null;

    private static ?string $legacyResult = null;

    private static mixed $legacyAccount = '';

    private static ?string $legacyReason = null;

    private static ?array $legacySession = null;

    private static string $headerReason = '';

    public function __construct(private readonly string $stream = 'php://stderr')
    {
    }

    public static function getSubscribedEvents(): array
    {
        return [
            LoginFailureEvent::class => 'onLoginFailure',
            LoginSuccessEvent::class => [['onAccepted', 256], ['onLoginSuccess', -256]],
            KernelEvents::EXCEPTION => [['onException', 256]],
        ];
    }

    public function onLoginFailure(LoginFailureEvent $event): void
    {
        self::safely(function () use ($event): void {
            $passport = $event->getPassport();
            $account = $passport?->getBadge(UserBadge::class)?->getUserIdentifier()
                ?? json_decode($event->getRequest()->getContent())->username
                ?? '';

            $this->write('failed', self::way($event->getFirewallName(), $passport), $account);
        });
    }

    public function onAccepted(LoginSuccessEvent $event): void
    {
        $this->accepted = $event;
    }

    public function onLoginSuccess(LoginSuccessEvent $event): void
    {
        $this->accepted = null;
        if (!$event->getAuthenticatedToken() instanceof TwoFactorTokenInterface) {
            $this->writeAccepted('ok', $event);
        }
    }

    public function onException(): void
    {
        if ($this->accepted !== null) {
            $this->writeAccepted('failed', $this->accepted);
            $this->accepted = null;
        }
    }

    public function legacyAttempt(): void
    {
        self::openAttempt();
        self::decide(null);
    }

    /**
     * @param object $account the user SuiteCRM has just loaded
     */
    public function legacyAccount(object $account): void
    {
        if (self::$legacyReason !== null) {
            if ($account === ($GLOBALS['current_user'] ?? null)) {
                self::$legacyAccount = $account->user_name;
                self::decide($account);
            }
        } elseif (function_exists('validate_user') && self::calledBy('validate_user')) {
            self::decideForSoapCall($account);
        }
    }

    public function legacyHeaderPassword(): void
    {
        if (!isset($_SERVER['PHP_AUTH_PW'])) {
            return;
        }
        self::$headerReason = self::reasonForHeader((string) ($_SERVER['PHP_AUTH_USER'] ?? ''));
        if (self::$headerReason !== '') {
            $_SERVER['PHP_AUTH_PW'] = bin2hex(random_bytes(32));
        }
    }

    public function legacyFailure(): void
    {
        if (self::$legacyResult === 'failed' && isset($_SESSION['login_user_name'])) {
            self::$legacyAccount = $_SESSION['login_user_name'];
            self::$legacyReason = self::$legacyReason === 'check' ? '' : self::$legacyReason;
        }
        if (self::$legacyResult !== null) {
            self::$legacyResult = 'failed';
        }
    }

    public function legacySuccess(): void
    {
        self::$legacyResult = 'ok';
        self::$legacyAccount = $GLOBALS['current_user']->user_name ?? '';
        self::$legacyReason = null;
    }

    public function legacyFinish(): void
    {
        self::safely(fn () => self::answerLikeAWrongPassword());
        self::safely(fn () => $this->legacyLine());
        self::$legacyResult = null;
        self::$legacyReason = null;
        self::$legacySession = null;
    }

    private static function openAttempt(): void
    {
        self::$legacyResult = 'failed';
        self::$legacyAccount = '';
        self::$legacySession ??= $_SESSION ?? [];
    }

    /**
     * @param ?object $account the user the password belongs to; null while none is loaded
     */
    private static function decide(?object $account): void
    {
        self::$legacyReason = self::reason($account);
        $GLOBALS['login_error'] = self::$legacyReason === '' ? '' : 'this way in is closed for the account';
    }

    private static function calledBy(string $function): bool
    {
        return in_array($function, array_column(debug_backtrace(DEBUG_BACKTRACE_IGNORE_ARGS), 'function'), true);
    }

    /**
     * @return string why the calendar refuses the password of the HTTP header: method, factor or check; empty when SuiteCRM may compare it
     */
    private static function reasonForHeader(string $account): string
    {
        if (getenv('AUTH_TYPE') !== 'native') {
            return 'method';
        }
        $database = \DBManagerFactory::getInstance();
        $protected = $database->getOne('SELECT COUNT(*) FROM users WHERE deleted = 0 AND is_totp_enabled = 1 AND user_name = ' . $database->quoted($account));

        return match (true) {
            !is_numeric($protected) => 'check',
            (int) $protected > 0 => 'factor',
            default => '',
        };
    }

    private static function decideForSoapCall(object $account): void
    {
        $reason = self::reason($account);
        if ($reason === '' && (empty($account->factor_auth) || \AuthenticationController::isInsecureApiAuthAllowed())) {
            return;
        }
        $account->factor_auth = 1;
        $GLOBALS['sugar_config']['allow_insecure_api_auth'] = false;
        \SugarConfig::getInstance()->clearCache('allow_insecure_api_auth');
        self::openAttempt();
        self::$legacyAccount = $account->user_name;
        self::$legacyReason = $reason;
    }

    /**
     * @return string why the legacy ways refuse the account: method, factor or check when nothing answered; empty when they let it in
     */
    private static function reason(?object $account): string
    {
        $row = (array) ($account->fetched_row ?? []);

        return match (true) {
            getenv('AUTH_TYPE') !== 'native' => 'method',
            !empty($row['is_totp_enabled']), self::$legacyReason === 'factor' => 'factor',
            !array_key_exists('is_totp_enabled', $row) => 'check',
            default => '',
        };
    }

    private static function answerLikeAWrongPassword(): void
    {
        if (self::$legacyResult !== 'failed' && !isset($_SERVER['PHP_AUTH_PW'])) {
            return;
        }
        if ((string) self::$legacyReason !== '') {
            $_SESSION = ['login_user_name' => $_REQUEST['user_name'] ?? '', 'waiting_error' => '', 'hasExpiredPassword' => '0'] + self::$legacySession;
            $_SESSION['login_error'] = translate('ERR_INVALID_PASSWORD', 'Users');
        }
        unset($_SESSION['login_password']);
    }

    /**
     * @param callable(): mixed $step a step of the log; an error in it is reported by class and place and stops no sign-in
     */
    private static function safely(callable $step): void
    {
        try {
            $step();
        } catch (\Throwable $error) {
            error_log(sprintf('the sign-in log failed: %s in %s, line %d', $error::class, basename($error->getFile()), $error->getLine()));
        }
    }

    private function legacyLine(): void
    {
        $script = (string) ($_SERVER['SCRIPT_NAME'] ?? '');
        $form = str_ends_with($script, '/index.php') && !str_ends_with($script, '/Api/index.php');
        $factor = !empty($GLOBALS['current_user']->factor_auth);
        $factorOpen = $factor && empty($_SESSION['user_factor_authenticated']);
        $code = $_REQUEST['factor_token'] ?? '';

        if (self::$legacyResult !== null) {
            if (!$form || self::$legacyResult === 'failed' || !$factorOpen) {
                $this->write(self::$legacyResult, $form ? 'legacy' : 'api', self::$legacyAccount, (string) self::$legacyReason);
            }
        } elseif (str_ends_with($script, '/Api/index.php')) {
            $this->tokenRequest();
        } elseif (preg_grep('/^X-WebDAV-Status: 40[13] /', headers_list())) {
            $asked = class_exists('HTTP_WebDAV_Server_vCal', false) && !isset($_SESSION['authenticated_user_id']);
            $this->write('failed', 'calendar', self::calendarAccount(), $asked ? self::$headerReason : '');
        } elseif ($factor && $code && ($factorOpen || $code === ($_SESSION['factor_token'] ?? null))) {
            $this->write($factorOpen ? 'failed' : 'ok', 'otp', $GLOBALS['current_user']->user_name);
        }
    }

    /**
     * @return mixed the account the calendar compared: vCal checks the password of the header, iCal the key of the link
     */
    private static function calendarAccount(): mixed
    {
        $fields = $_REQUEST;
        if (!empty($_SERVER['PATH_INFO'])) {
            parse_str(ltrim(urldecode((string) $_SERVER['PATH_INFO']), '/'), $fields);
        }
        $header = [$_SERVER['PHP_AUTH_USER'] ?? ''];
        $link = [$fields['user_id'] ?? '', $fields['email'] ?? '', $fields['user_name'] ?? ''];
        $named = class_exists('HTTP_WebDAV_Server_vCal', false) ? [...$header, ...$link] : [...$link, ...$header];

        return current(array_filter($named));
    }

    private function tokenRequest(): void
    {
        $status = (int) http_response_code();
        $issued = $status === 200 && preg_grep('~^content-type: application/json~i', headers_list());
        $answered = $issued || ($status >= 400 && $status !== 405);
        if (!$answered || !str_ends_with(explode('?', (string) $_SERVER['REQUEST_URI'])[0], '/access_token')) {
            return;
        }

        $fields = (array) Request::createFromEnvironment(new Environment($_SERVER))->getParsedBody();
        $user = $status !== 401 && ($fields['grant_type'] ?? '') === 'password' ? $fields['username'] ?? '' : null;
        $this->write($issued ? 'ok' : 'failed', 'oauth', $user ?? $fields['client_id'] ?? $_SERVER['PHP_AUTH_USER'] ?? '');
    }

    private function writeAccepted(string $result, LoginSuccessEvent $event): void
    {
        self::safely(function () use ($result, $event): void {
            $passport = $event->getPassport();
            $this->write($result, self::way($event->getFirewallName(), $passport), $passport->getBadge(UserBadge::class)?->getUserIdentifier());
        });
    }

    private function write(string $result, string $way, mixed $account, string $reason = ''): void
    {
        $line = sprintf('signin result=%s way=%s account="%s" address="%s"', $result, $way, self::capped($account), self::address());
        file_put_contents($this->stream, $line . ($reason === '' ? '' : " reason={$reason}") . "\n", FILE_APPEND);
    }

    private static function way(string $firewall, ?Passport $passport): string
    {
        if ($passport?->hasBadge(TwoFactorCodeCredentials::class)) {
            return 'otp';
        }

        return $firewall === 'main' ? self::WAYS[getenv('AUTH_TYPE')] ?? 'password' : 'password';
    }

    private static function capped(mixed $value): string
    {
        $max = (int) (getenv('SUITECRM_SIGNIN_LOG_FIELD_MAX_BYTES') ?: throw new \UnexpectedValueException('SUITECRM_SIGNIN_LOG_FIELD_MAX_BYTES is not set'));
        $text = is_string($value) ? $value : '';
        if (strlen($text) > $max || strlen(self::escaped($text)) > $max) {
            $text = self::visible($text);
        }
        preg_match(self::WHOLE_CHARACTERS, substr(self::escaped(substr($text, 0, $max)), 0, $max), $whole);

        return $whole[0];
    }

    /**
     * @return string the text as escaped printable ASCII
     */
    private static function escaped(string $text): string
    {
        $quoted = (string) json_encode($text, JSON_INVALID_UTF8_SUBSTITUTE | JSON_UNESCAPED_SLASHES);

        return str_replace("\x7f", '\u007f', substr($quoted, 1, -1));
    }

    /**
     * @return string the text without what a database or a directory skips when it compares names: control characters, marks and repeated spaces
     */
    private static function visible(string $text): string
    {
        return trim((string) preg_replace([self::SKIPPED, '/\s+/u'], ['', ' '], mb_scrub($text, 'UTF-8')));
    }

    private static function address(): string
    {
        $address = (string) ($_SERVER['REMOTE_ADDR'] ?? '');
        $forwarded = (string) ($_SERVER['HTTP_X_FORWARDED_FOR'] ?? '');
        if ($forwarded !== '' && IpUtils::checkIp($address, explode(',', (string) getenv('TRUSTED_PROXIES')))) {
            $address = trim(substr($forwarded, (int) strrpos(',' . $forwarded, ',')));
        }

        return filter_var($address, FILTER_VALIDATE_IP) ?: 'invalid';
    }
}
