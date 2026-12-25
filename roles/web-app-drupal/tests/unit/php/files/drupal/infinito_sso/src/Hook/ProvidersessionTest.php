<?php

declare(strict_types=1);

use Drupal\Core\Routing\TrustedRedirectResponse;
use Drupal\Core\Site\Settings;
use Drupal\infinito_sso\Hook\ProviderSession;
use PHPUnit\Framework\Attributes\RunTestsInSeparateProcesses;
use PHPUnit\Framework\TestCase;
use Symfony\Component\HttpFoundation\RedirectResponse;
use Symfony\Component\HttpFoundation\RequestStack;
use Symfony\Component\HttpFoundation\Response;
use Symfony\Component\HttpKernel\Event\ResponseEvent;

#[RunTestsInSeparateProcesses]
final class ProvidersessionTest extends TestCase
{
    private const LOGOUT = 'https://sso.example.invalid/logout';

    private RequestStack $requests;

    protected function setUp(): void
    {
        require_once dirname(__DIR__, 4) . '/drupal_stubs.php';
        require_once dirname(__DIR__, 4) . '/symfony_stubs.php';
        $source = dirname(__DIR__, 8) . '/files/drupal/infinito_sso/src';
        require_once "{$source}/Policy.php";
        require_once "{$source}/Hook/ProviderSession.php";
        $this->requests = new RequestStack();
        Settings::$values = ['infinito_sso' => [
            'administrator' => 'root',
            'administratorGroup' => '/administrators',
            'groupRoles' => [],
            'groupsClaim' => 'groups',
            'localForm' => false,
            'loginLabel' => 'Sign in',
            'logoutUrl' => self::LOGOUT,
            'usernameClaim' => 'preferred_username',
        ]];
    }

    private function signIn(): void
    {
        (new ProviderSession($this->requests))->remember(null, ['tokens' => ['id_token' => 'a token&more']]);
    }

    private function answerTo(bool $logout, Response $response): Response
    {
        $session = new ProviderSession($this->requests);
        if ($logout) {
            $session->recall();
        }
        $event = new ResponseEvent($response);
        $session->endAtProvider($event);

        return $event->getResponse();
    }

    public function testALogoutGoesOnToTheProviderAndBack(): void
    {
        $this->signIn();
        $answer = $this->answerTo(true, new RedirectResponse('/'));

        self::assertInstanceOf(TrustedRedirectResponse::class, $answer);
        [$address, $query] = explode('?', $answer->getTargetUrl());
        parse_str($query, $parameters);
        self::assertSame(self::LOGOUT, $address);
        self::assertSame(
            ['id_token_hint' => 'a token&more', 'post_logout_redirect_uri' => 'https://cms.example.invalid/'],
            $parameters,
        );
    }

    public function testNoOtherAnswerLeadsToTheProvider(): void
    {
        $redirect = new RedirectResponse('/');
        self::assertSame($redirect, $this->answerTo(true, $redirect), 'a local account has no session at the provider');

        $this->signIn();
        self::assertSame($redirect, $this->answerTo(false, $redirect), 'a redirect without a logout stays');
        $page = new Response();
        self::assertSame($page, $this->answerTo(true, $page), 'a page stays a page');

        Settings::$values = [];
        self::assertSame($redirect, $this->answerTo(true, $redirect), 'the platform sign-in is off');
    }
}
