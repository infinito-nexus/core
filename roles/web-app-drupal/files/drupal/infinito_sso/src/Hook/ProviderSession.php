<?php

declare(strict_types=1);

namespace Drupal\infinito_sso\Hook;

use Drupal\Core\Hook\Attribute\Hook;
use Drupal\Core\Routing\TrustedRedirectResponse;
use Drupal\Core\Url;
use Drupal\infinito_sso\Policy;
use Symfony\Component\EventDispatcher\EventSubscriberInterface;
use Symfony\Component\HttpFoundation\RedirectResponse;
use Symfony\Component\HttpFoundation\RequestStack;
use Symfony\Component\HttpKernel\Event\ResponseEvent;
use Symfony\Component\HttpKernel\KernelEvents;

final class ProviderSession implements EventSubscriberInterface
{
    private const string ID_TOKEN = 'infinito_sso.id_token';

    private ?string $idToken = null;

    public function __construct(private readonly RequestStack $requestStack)
    {
    }

    public static function getSubscribedEvents(): array
    {
        return [KernelEvents::RESPONSE => 'endAtProvider'];
    }

    #[Hook('openid_connect_post_authorize')]
    /**
     * @param array<string, mixed> $context Sign-in context of openid_connect.
     */
    public function remember(mixed $account, array $context): void
    {
        $this->requestStack->getSession()->set(self::ID_TOKEN, $context['tokens']['id_token']);
    }

    #[Hook('user_logout')]
    public function recall(): void
    {
        $this->idToken = $this->requestStack->getSession()->get(self::ID_TOKEN);
    }

    public function endAtProvider(ResponseEvent $event): void
    {
        $policy = Policy::active();
        if ($policy === null || $this->idToken === null || !$event->getResponse() instanceof RedirectResponse) {
            return;
        }

        $front = Url::fromRoute('<front>')->setAbsolute()->toString(true)->getGeneratedUrl();
        $query = http_build_query(['id_token_hint' => $this->idToken, 'post_logout_redirect_uri' => $front]);
        $event->setResponse(new TrustedRedirectResponse("{$policy->logoutUrl}?{$query}"));
    }
}
