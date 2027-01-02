<?php

declare(strict_types=1);

namespace Symfony\Component\HttpFoundation {
    class ParameterBag
    {
        public function __construct(protected array $parameters = [])
        {
        }

        public function all(): array
        {
            return $this->parameters;
        }

        public function get(string $key, mixed $default = null): mixed
        {
            return $this->parameters[$key] ?? $default;
        }

        public function has(string $key): bool
        {
            return \array_key_exists($key, $this->parameters);
        }
    }

    final class Request
    {
        public ParameterBag $attributes;

        public ParameterBag $request;

        public ParameterBag $query;

        public ParameterBag $headers;

        public function __construct(
            array $attributes = [],
            array $request = [],
            array $query = [],
            array $headers = [],
            private ?string $user = null,
            private ?string $clientIp = null,
            private string $content = '',
            private string $format = 'form'
        ) {
            $this->attributes = new ParameterBag($attributes);
            $this->request = new ParameterBag($request);
            $this->query = new ParameterBag($query);
            $this->headers = new ParameterBag($headers);
        }

        public function getContent(): string
        {
            return $this->content;
        }

        public function getContentTypeFormat(): string
        {
            return $this->format;
        }

        public function getUser(): ?string
        {
            return $this->user;
        }

        public function getClientIp(): ?string
        {
            return $this->clientIp;
        }
    }

    final class RequestStack
    {
        public function __construct(private ?Request $main = null)
        {
        }

        public function getMainRequest(): ?Request
        {
            return $this->main;
        }
    }

    class Response
    {
        public function __construct(protected string $content = '', private int $status = 200)
        {
        }

        public function getContent(): string
        {
            return $this->content;
        }

        public function isSuccessful(): bool
        {
            return $this->status >= 200 && $this->status < 300;
        }
    }

    final class JsonResponse extends Response
    {
        public function setData(mixed $data): void
        {
            $this->content = json_encode($data, JSON_THROW_ON_ERROR);
        }
    }
}

namespace Symfony\Component\HttpKernel\Event {
    use Symfony\Component\HttpFoundation\Request;
    use Symfony\Component\HttpFoundation\Response;

    final class ResponseEvent
    {
        public function __construct(private Request $request, private Response $response, private bool $main = true)
        {
        }

        public function getRequest(): Request
        {
            return $this->request;
        }

        public function getResponse(): Response
        {
            return $this->response;
        }

        public function isMainRequest(): bool
        {
            return $this->main;
        }
    }
}

namespace Shopware\Core\Framework\Validation\DataBag {
    use Symfony\Component\HttpFoundation\ParameterBag;

    final class RequestDataBag extends ParameterBag
    {
    }
}

namespace Shopware\Core\Framework {
    final class Context
    {
    }
}

namespace Shopware\Core\Framework\DataAbstractionLayer\Search {
    final class Criteria
    {
        public array $associations = [];

        public function __construct(public readonly ?array $ids = null)
        {
        }

        public function addAssociation(string $path): static
        {
            $this->associations[] = $path;

            return $this;
        }
    }

    final class EntitySearchResult
    {
        public function __construct(private ?object $first)
        {
        }

        public function getEntities(): static
        {
            return $this;
        }

        public function first(): ?object
        {
            return $this->first;
        }
    }
}

namespace Shopware\Core\Framework\DataAbstractionLayer {
    use Shopware\Core\Checkout\Document\DocumentEntity;
    use Shopware\Core\Framework\Context;
    use Shopware\Core\Framework\DataAbstractionLayer\Search\Criteria;
    use Shopware\Core\Framework\DataAbstractionLayer\Search\EntitySearchResult;

    final class EntityRepository
    {
        /**
         * @param array<string, ?string> $customers the customer of the order by document id, null for a deleted one; a document that is not listed ends the search with an error
         */
        public function __construct(private array $customers = [])
        {
        }

        public function search(Criteria $criteria, Context $context): EntitySearchResult
        {
            if (!\array_key_exists($criteria->ids[0], $this->customers)) {
                throw new \RuntimeException('the database is gone');
            }
            $customer = $this->customers[$criteria->ids[0]];
            $loaded = \in_array('order.orderCustomer', $criteria->associations, true);

            return new EntitySearchResult(new DocumentEntity($customer, $loaded));
        }
    }
}

namespace Shopware\Core\Checkout\Customer {
    final class CustomerEntity
    {
        public function __construct(private string $id)
        {
        }

        public function getId(): string
        {
            return $this->id;
        }
    }
}

namespace Shopware\Core\Checkout\Document {
    final class DocumentEntity
    {
        /**
         * @param string|null $customer the customer of the order; null when it was deleted
         * @param bool $loaded whether the search loaded the order
         */
        public function __construct(private ?string $customer, private bool $loaded)
        {
        }

        public function getOrder(): ?static
        {
            return $this->loaded ? $this : null;
        }

        public function getOrderCustomer(): static
        {
            return $this;
        }

        public function getCustomerId(): ?string
        {
            return $this->customer;
        }
    }
}

namespace Shopware\Core\System\SalesChannel {
    final class ContextTokenResponse
    {
    }

    final class SalesChannelContext
    {
        public function __construct(private ?object $customer = null)
        {
        }

        public function getCustomer(): ?object
        {
            return $this->customer;
        }

        public function getContext(): \Shopware\Core\Framework\Context
        {
            return new \Shopware\Core\Framework\Context();
        }
    }
}

namespace Shopware\Core\Checkout\Customer\SalesChannel {
    use Shopware\Core\Framework\Validation\DataBag\RequestDataBag;
    use Shopware\Core\System\SalesChannel\ContextTokenResponse;
    use Shopware\Core\System\SalesChannel\SalesChannelContext;

    abstract class AbstractLoginRoute
    {
        abstract public function getDecorated(): AbstractLoginRoute;

        abstract public function login(RequestDataBag $data, SalesChannelContext $context): ContextTokenResponse;
    }
}

namespace Shopware\Core\Checkout\Order\SalesChannel {
    use Shopware\Core\Framework\DataAbstractionLayer\Search\Criteria;
    use Shopware\Core\System\SalesChannel\SalesChannelContext;
    use Symfony\Component\HttpFoundation\Request;

    final class OrderRouteResponse
    {
    }

    abstract class AbstractOrderRoute
    {
        abstract public function getDecorated(): AbstractOrderRoute;

        abstract public function load(Request $request, SalesChannelContext $context, Criteria $criteria): OrderRouteResponse;
    }
}

namespace Shopware\Core\Checkout\Document\SalesChannel {
    use Shopware\Core\System\SalesChannel\SalesChannelContext;
    use Symfony\Component\HttpFoundation\Request;
    use Symfony\Component\HttpFoundation\Response;

    abstract class AbstractDocumentRoute
    {
        abstract public function getDecorated(): AbstractDocumentRoute;

        abstract public function download(
            string $documentId,
            Request $request,
            SalesChannelContext $context,
            string $deepLinkCode = '',
            string $fileType = 'pdf'
        ): Response;
    }
}

namespace {
    final class PhpStreams
    {
        public mixed $context = null;

        private static array $written = [];

        private static ?\Throwable $error = null;

        private string $path = '';

        /**
         * @param callable(): void $action
         * @param \Throwable $error what every write to a php:// stream throws
         * @return string what the action reported through error_log
         */
        public static function broken(callable $action, \Throwable $error): string
        {
            $report = tempnam(sys_get_temp_dir(), 'report');
            $before = ini_set('error_log', $report);
            self::$error = $error;

            try {
                self::during($action);

                return (string) file_get_contents($report);
            } finally {
                self::$error = null;
                ini_set('error_log', (string) $before);
                unlink($report);
            }
        }

        /**
         * @param callable(): void $action
         * @return array<string, string> what the action wrote to each php:// stream
         */
        public static function during(callable $action): array
        {
            self::$written = [];
            stream_wrapper_unregister('php');
            stream_wrapper_register('php', self::class);

            try {
                $action();
            } finally {
                stream_wrapper_restore('php');
            }

            return self::$written;
        }

        public function stream_open(string $path): bool
        {
            $this->path = $path;

            return true;
        }

        public function stream_write(string $data): int
        {
            if (self::$error !== null) {
                throw self::$error;
            }

            self::$written[$this->path] = (self::$written[$this->path] ?? '') . $data;

            return \strlen($data);
        }
    }
}
