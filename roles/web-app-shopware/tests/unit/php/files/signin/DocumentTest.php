<?php

declare(strict_types=1);

use App\InfinitoRbac\DocumentSignInLog;
use App\InfinitoRbac\SignInLog;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;
use Shopware\Core\Checkout\Document\SalesChannel\AbstractDocumentRoute;
use Shopware\Core\System\SalesChannel\SalesChannelContext;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\RequestStack;
use Symfony\Component\HttpFoundation\Response;

require_once dirname(__DIR__) . '/framework.php';
require_once dirname(__DIR__, 7) . '/roles/web-app-shopware/files/php/signin/log.php';
require_once dirname(__DIR__, 7) . '/roles/web-app-shopware/files/php/signin/document.php';

final class DocumentRouteOfShopware extends AbstractDocumentRoute
{
    public array $asked = [];

    /**
     * @param Response|null $document what the route answers; null refuses the guest
     */
    public function __construct(private readonly ?Response $document)
    {
    }

    public function getDecorated(): AbstractDocumentRoute
    {
        throw new LogicException('nothing is decorated');
    }

    public function download(string $documentId, Request $request, SalesChannelContext $context, string $deepLinkCode = '', ?string $fileType = null): Response
    {
        $this->asked = [$documentId, $request, $context, $deepLinkCode, $fileType];

        return $this->document ?? throw new RuntimeException('Wrong credentials for guest authentication.');
    }
}

final class DocumentTest extends TestCase
{
    private static function logged(AbstractDocumentRoute $route): DocumentSignInLog
    {
        return new DocumentSignInLog($route, new SignInLog(new RequestStack(new Request(clientIp: '203.0.113.7')), 256));
    }

    public static function visitors(): array
    {
        return ['guest' => [null], 'customer who does not own the order' => [new stdClass()]];
    }

    #[DataProvider('visitors')]
    public function testARefusedGuestLeavesALineAlsoFromTheSessionOfAnotherCustomer(?object $customer): void
    {
        $route = self::logged(new DocumentRouteOfShopware(null));
        $request = new Request(request: ['email' => 'gus@example.test', 'zipcode' => 'wrong']);

        $written = PhpStreams::during(function () use ($route, $request, $customer): void {
            try {
                $route->download('document', $request, new SalesChannelContext($customer), 'code');
                $this->fail('the refusal must reach the visitor');
            } catch (RuntimeException $refusal) {
                $this->assertStringStartsWith('Wrong credentials', $refusal->getMessage());
            }
        });

        $this->assertSame(['php://stderr' => "signin result=failed way=guest account=\"gus@example.test\" address=\"203.0.113.7\"\n"], $written);
    }

    public static function fileTypes(): array
    {
        return ['store API, by the Accept header' => [null], 'storefront' => ['html']];
    }

    #[DataProvider('fileTypes')]
    public function testAnAcceptedGuestGetsTheDocumentAskedFor(?string $fileType): void
    {
        $document = new Response('%PDF');
        $shopware = new DocumentRouteOfShopware($document);
        $arguments = ['document', new Request(query: ['email' => 'gus@example.test']), new SalesChannelContext(), 'code', $fileType];

        $written = PhpStreams::during(fn () => $this->assertSame($document, self::logged($shopware)->download(...$arguments)));

        $this->assertSame($arguments, $shopware->asked);
        $this->assertSame(['php://stderr' => "signin result=ok way=guest account=\"gus@example.test\" address=\"203.0.113.7\"\n"], $written);
    }

    public function testACustomerWhoSendsTheAddressOfSomebodyElseGetsNoAcceptedLine(): void
    {
        $route = self::logged(new DocumentRouteOfShopware(new Response()));
        $request = new Request(query: ['email' => 'gus@example.test']);

        $this->assertSame([], PhpStreams::during(static fn () => $route->download('document', $request, new SalesChannelContext(new stdClass()), 'code')));
    }

    public function testADocumentWithoutCredentialsIsNoSignIn(): void
    {
        $route = self::logged(new DocumentRouteOfShopware(new Response()));

        $this->assertSame([], PhpStreams::during(static fn () => $route->download('document', new Request(), new SalesChannelContext(new stdClass()))));
    }

    public function testShopwareStillReachesTheRouteBehindTheLog(): void
    {
        $route = new DocumentRouteOfShopware(null);

        $this->assertSame($route, self::logged($route)->getDecorated());
    }
}
