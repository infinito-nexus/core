<?php

declare(strict_types=1);

use App\InfinitoRbac\GuestSignInLog;
use App\InfinitoRbac\SignInLog;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;
use Shopware\Core\Checkout\Order\SalesChannel\AbstractOrderRoute;
use Shopware\Core\Checkout\Order\SalesChannel\OrderRouteResponse;
use Shopware\Core\Framework\DataAbstractionLayer\Search\Criteria;
use Shopware\Core\System\SalesChannel\SalesChannelContext;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\RequestStack;

require_once dirname(__DIR__) . '/framework.php';
require_once dirname(__DIR__, 7) . '/roles/web-app-shopware/files/php/signin/log.php';
require_once dirname(__DIR__, 7) . '/roles/web-app-shopware/files/php/signin/guest.php';

final class GuestTest extends TestCase
{
    private const SENT = ['email' => 'gus@example.test', 'zipcode' => '12345'];

    private static function route(OrderRouteResponse|\Throwable $answer): AbstractOrderRoute
    {
        return new class ($answer) extends AbstractOrderRoute {
            public function __construct(private readonly OrderRouteResponse|\Throwable $answer)
            {
            }

            public function getDecorated(): AbstractOrderRoute
            {
                throw new \LogicException('nothing is decorated');
            }

            public function load(Request $request, SalesChannelContext $context, Criteria $criteria): OrderRouteResponse
            {
                return $this->answer instanceof \Throwable ? throw $this->answer : $this->answer;
            }
        };
    }

    /**
     * @return array{0: mixed, 1: array<string, string>} the answer or the exception, and the written streams
     */
    private static function load(OrderRouteResponse|\Throwable $answer, Request $request, ?object $customer = null): array
    {
        $log = new SignInLog(new RequestStack(new Request(clientIp: '203.0.113.7')), 256);
        $route = new GuestSignInLog(self::route($answer), $log);
        $given = null;

        $written = PhpStreams::during(static function () use ($route, $request, $customer, &$given): void {
            try {
                $given = $route->load($request, new SalesChannelContext($customer), new Criteria());
            } catch (\RuntimeException $exception) {
                $given = $exception;
            }
        });

        return [$given, $written];
    }

    public static function requests(): array
    {
        return [
            'storefront' => [new Request(query: self::SENT)],
            'store API' => [new Request(request: self::SENT)],
        ];
    }

    #[DataProvider('requests')]
    public function testAGuestOrderLeavesALineAndKeepsItsAnswer(Request $request): void
    {
        $end = " way=guest account=\"gus@example.test\" address=\"203.0.113.7\"\n";
        $answer = new OrderRouteResponse();
        $wrong = new \RuntimeException('Wrong credentials for guest authentication.');

        $this->assertSame([$answer, ['php://stderr' => "signin result=ok$end"]], self::load($answer, $request));
        $this->assertSame([$wrong, ['php://stderr' => "signin result=failed$end"]], self::load($wrong, $request));
    }

    public function testAListOfOrdersWithoutCredentialsLeavesNoLine(): void
    {
        $answer = new OrderRouteResponse();

        $this->assertSame([$answer, []], self::load($answer, new Request()));
    }

    public function testASignedInCustomerLeavesNoLine(): void
    {
        $answer = new OrderRouteResponse();

        $this->assertSame([$answer, []], self::load($answer, new Request(query: self::SENT), new \stdClass()));
    }

    public function testShopwareStillReachesTheRouteBehindTheLog(): void
    {
        $route = self::route(new OrderRouteResponse());
        $log = new SignInLog(new RequestStack(), 256);

        $this->assertSame($route, (new GuestSignInLog($route, $log))->getDecorated());
    }
}
