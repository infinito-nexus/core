<?php

declare(strict_types=1);

namespace Symfony\Component\EventDispatcher {
    interface EventSubscriberInterface
    {
        public static function getSubscribedEvents(): array;
    }
}

namespace Symfony\Component\HttpFoundation {
    final class Request
    {
        public const HEADER_X_FORWARDED_FOR = 2;
        public const HEADER_X_FORWARDED_HOST = 4;
        public const HEADER_X_FORWARDED_PROTO = 8;
        public const HEADER_X_FORWARDED_PORT = 16;
        public const HEADER_X_FORWARDED_PREFIX = 32;
    }

    class Response
    {
    }

    class RedirectResponse extends Response
    {
        public function __construct(private readonly string $url)
        {
        }

        public function getTargetUrl(): string
        {
            return $this->url;
        }
    }

    final class RequestStack
    {
        private array $session = [];

        public function getSession(): self
        {
            return $this;
        }

        public function set(string $name, mixed $value): void
        {
            $this->session[$name] = $value;
        }

        public function get(string $name): mixed
        {
            return $this->session[$name] ?? null;
        }

        public function clear(): void
        {
            $this->session = [];
        }
    }
}

namespace Symfony\Component\HttpKernel\Exception {
    final class AccessDeniedHttpException extends \RuntimeException
    {
    }
}

namespace Symfony\Component\HttpKernel {
    final class KernelEvents
    {
        public const RESPONSE = 'kernel.response';
    }
}

namespace Symfony\Component\HttpKernel\Event {
    use Symfony\Component\HttpFoundation\Response;

    final class ResponseEvent
    {
        public function __construct(private Response $response)
        {
        }

        public function getResponse(): Response
        {
            return $this->response;
        }

        public function setResponse(Response $response): void
        {
            $this->response = $response;
        }
    }
}

namespace Drupal\Core\Routing {
    final class TrustedRedirectResponse extends \Symfony\Component\HttpFoundation\RedirectResponse
    {
    }
}
