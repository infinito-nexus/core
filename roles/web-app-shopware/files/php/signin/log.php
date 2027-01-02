<?php

declare(strict_types=1);

namespace App\InfinitoRbac;

use Symfony\Component\DependencyInjection\Attribute\Exclude;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\RequestStack;
use Symfony\Component\HttpKernel\Event\ResponseEvent;

#[Exclude]
final class SignInLog
{
    private const GRANT_WAYS = [
        'password' => 'password',
        'client_credentials' => 'access-key',
        'refresh_token' => 'refresh',
        'heptacom_admin_open_auth_one_time_token' => 'sso',
    ];

    private const SKIPPED = '/[\p{C}\p{M}\x{6de}\x{fc5e}-\x{fc63}\x{fcf2}-\x{fcf4}\x{fe70}-\x{fe7f}\x{ff9e}\x{ff9f}]+/u';

    /**
     * @param int $fieldMaxBytes the most bytes of an escaped account that reach the line
     */
    public function __construct(private readonly RequestStack $requests, private readonly int $fieldMaxBytes)
    {
    }

    public function __invoke(ResponseEvent $event): void
    {
        if (!$event->isMainRequest()) {
            return;
        }

        $request = $event->getRequest();

        self::safely(fn () => match ($request->attributes->get('_route')) {
            'api.oauth.token' => $this->token($request, $event->getResponse()->isSuccessful()),
            'api.mcp.endpoint' => $this->mcp($request),
            default => null,
        });
    }

    /**
     * @param string $way the fixed word of the way in
     * @param mixed $account what the visitor sent as the account; anything but a scalar counts as empty
     */
    public function write(string $way, mixed $account, bool $ok): void
    {
        self::safely(fn () => file_put_contents('php://stderr', sprintf(
            "signin result=%s way=%s account=\"%s\" address=\"%s\"\n",
            $ok ? 'ok' : 'failed',
            $way,
            $this->field(\is_scalar($account) ? (string) $account : ''),
            filter_var($this->requests->getMainRequest()?->getClientIp(), FILTER_VALIDATE_IP) ?: 'invalid'
        )));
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

    /**
     * @param callable(): mixed $route the route that compares the e-mail address and zip code of a guest order
     * @param null|callable(): bool $compared whether that comparison let the visitor in, asked once the route has answered; null when nothing else can
     */
    public function guest(Request $request, callable $route, ?callable $compared = null): mixed
    {
        $account = $request->query->all()['email'] ?? $request->request->all()['email'] ?? null;

        if ($account === null) {
            return $route();
        }

        $response = null;

        try {
            return $response = $route();
        } finally {
            self::safely(function () use ($response, $compared, $account): void {
                if ($response === null || $compared === null || $compared()) {
                    $this->write('guest', $account, $response !== null);
                }
            });
        }
    }

    private function token(Request $request, bool $ok): void
    {
        $sent = $request->getContentTypeFormat() === 'json'
            ? (array) json_decode($request->getContent(), true, 512, JSON_BIGINT_AS_STRING)
            : $request->request->all();
        $grant = $sent['grant_type'] ?? null;
        $way = \is_string($grant) ? self::GRANT_WAYS[$grant] ?? null : null;

        if ($way === null || ($ok && $way === 'refresh')) {
            return;
        }

        $this->write($way, match ($way) {
            'password' => $sent['username'] ?? null,
            'access-key' => ($sent['client_id'] ?? null) ?: $request->getUser(),
            default => null,
        }, $ok);
    }

    private function mcp(Request $request): void
    {
        if ($request->headers->has('sw-access-key') && $request->headers->has('sw-secret-access-key')) {
            $this->write(
                'mcp',
                $request->headers->get('sw-access-key'),
                $request->attributes->get('oauth_pre_authenticated') === true
            );
        }
    }

    /**
     * @return string the value as escaped printable ASCII
     */
    private static function escaped(string $value): string
    {
        $quoted = (string) json_encode($value, JSON_INVALID_UTF8_SUBSTITUTE | JSON_UNESCAPED_SLASHES);

        return str_replace("\x7f", '\u007f', substr($quoted, 1, -1));
    }

    /**
     * @return string the value without what a database skips when it compares names: control characters, marks and repeated spaces
     */
    private static function visible(string $value): string
    {
        return trim((string) preg_replace([self::SKIPPED, '/\s+/u'], ['', ' '], mb_scrub($value, 'UTF-8')));
    }

    /**
     * @return string the escaped value; a longer one loses its invisible characters and is then cut between two escapes
     */
    private function field(string $value): string
    {
        if (\strlen($value) > $this->fieldMaxBytes || \strlen(self::escaped($value)) > $this->fieldMaxBytes) {
            $value = self::visible($value);
        }

        preg_match(
            '/^(?:[^\\\\]|\\\\[^u]|\\\\u(?!d[89ab])[0-9a-f]{4}|\\\\ud[89ab][0-9a-f]{2}\\\\u[0-9a-f]{4})*+/',
            substr(self::escaped(substr($value, 0, $this->fieldMaxBytes)), 0, $this->fieldMaxBytes),
            $kept
        );

        return $kept[0];
    }
}
