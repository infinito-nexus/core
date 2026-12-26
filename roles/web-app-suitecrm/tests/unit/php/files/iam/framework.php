<?php

declare(strict_types=1);

namespace App\Extension\Iam\backend\Security {
    function headers_list(): array
    {
        return $GLOBALS['responseHeaders'] ?? [];
    }
}

namespace Symfony\Component\EventDispatcher {
    if (!interface_exists(EventSubscriberInterface::class)) {
        interface EventSubscriberInterface
        {
            public static function getSubscribedEvents(): array;
        }
    }
}

namespace Symfony\Component\HttpKernel {
    if (!class_exists(KernelEvents::class)) {
        final class KernelEvents
        {
            public const EXCEPTION = 'kernel.exception';
        }
    }
}

namespace Symfony\Component\HttpFoundation {
    if (!class_exists(IpUtils::class)) {
        class IpUtils
        {
            public static function checkIp(string $address, array $networks): bool
            {
                foreach ($networks as $network) {
                    [$base, $bits] = explode('/', $network . '/32');
                    $mask = -1 << (32 - (int) $bits);
                    if ((ip2long($address) & $mask) === (ip2long($base) & $mask)) {
                        return true;
                    }
                }

                return false;
            }
        }
    }

    if (!class_exists(Request::class)) {
        class Request
        {
            public function __construct(private string $content)
            {
            }

            public function getContent(): string
            {
                return $this->content;
            }
        }
    }
}

namespace Scheb\TwoFactorBundle\Security\Authentication\Token {
    if (!interface_exists(TwoFactorTokenInterface::class)) {
        interface TwoFactorTokenInterface
        {
        }
    }
}

namespace Scheb\TwoFactorBundle\Security\Http\Authenticator\Passport\Credentials {
    if (!class_exists(TwoFactorCodeCredentials::class)) {
        class TwoFactorCodeCredentials
        {
        }
    }
}

namespace Symfony\Component\Security\Http\Authenticator\Passport\Badge {
    if (!class_exists(UserBadge::class)) {
        class UserBadge
        {
            public function __construct(private string $identifier)
            {
            }

            public function getUserIdentifier(): string
            {
                return $this->identifier;
            }
        }
    }
}

namespace Symfony\Component\Security\Http\Authenticator\Passport {
    if (!class_exists(Passport::class)) {
        class Passport
        {
            public function __construct(private array $badges)
            {
            }

            public function getBadge(string $badgeFqcn): ?object
            {
                foreach ($this->badges as $badge) {
                    if ($badge instanceof $badgeFqcn) {
                        return $badge;
                    }
                }

                return null;
            }

            public function hasBadge(string $badgeFqcn): bool
            {
                return $this->getBadge($badgeFqcn) !== null;
            }
        }
    }
}

namespace Symfony\Component\Security\Http\Event {
    use Symfony\Component\HttpFoundation\Request;
    use Symfony\Component\Security\Http\Authenticator\Passport\Passport;

    if (!class_exists(LoginSuccessEvent::class)) {
        class LoginSuccessEvent
        {
            public function __construct(private Passport $passport, private string $firewall = 'main', private ?object $token = null)
            {
            }

            public function getPassport(): Passport
            {
                return $this->passport;
            }

            public function getFirewallName(): string
            {
                return $this->firewall;
            }

            public function getAuthenticatedToken(): object
            {
                return $this->token ?? new \stdClass();
            }
        }
    }

    if (!class_exists(LoginFailureEvent::class)) {
        class LoginFailureEvent
        {
            public function __construct(private ?Passport $passport, private string $firewall = 'main', private string $body = '')
            {
            }

            public function getPassport(): ?Passport
            {
                return $this->passport;
            }

            public function getFirewallName(): string
            {
                return $this->firewall;
            }

            public function getRequest(): Request
            {
                return new Request($this->body);
            }
        }
    }
}

namespace Slim\Http {
    final class Environment
    {
        public function __construct(public readonly array $items)
        {
        }
    }

    final class Request
    {
        public static mixed $parsedBody = null;

        public static ?Environment $environment = null;

        public static function createFromEnvironment(Environment $environment): self
        {
            self::$environment = $environment;

            return new self();
        }

        public function getParsedBody(): mixed
        {
            return self::$parsedBody;
        }
    }
}
