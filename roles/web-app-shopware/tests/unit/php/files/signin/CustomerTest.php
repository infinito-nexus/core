<?php

declare(strict_types=1);

use App\InfinitoRbac\CustomerSignInLog;
use App\InfinitoRbac\SignInLog;
use PHPUnit\Framework\TestCase;
use Shopware\Core\Checkout\Customer\SalesChannel\AbstractLoginRoute;
use Shopware\Core\Framework\Validation\DataBag\RequestDataBag;
use Shopware\Core\System\SalesChannel\ContextTokenResponse;
use Shopware\Core\System\SalesChannel\SalesChannelContext;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\RequestStack;

require_once dirname(__DIR__) . '/framework.php';
require_once dirname(__DIR__, 7) . '/roles/web-app-shopware/files/php/signin/log.php';
require_once dirname(__DIR__, 7) . '/roles/web-app-shopware/files/php/signin/customer.php';

final class CustomerTest extends TestCase
{
    private static function route(ContextTokenResponse|\Throwable $answer): AbstractLoginRoute
    {
        return new class ($answer) extends AbstractLoginRoute {
            public function __construct(private readonly ContextTokenResponse|\Throwable $answer)
            {
            }

            public function getDecorated(): AbstractLoginRoute
            {
                throw new \LogicException('nothing is decorated');
            }

            public function login(RequestDataBag $data, SalesChannelContext $context): ContextTokenResponse
            {
                return $this->answer instanceof \Throwable ? throw $this->answer : $this->answer;
            }
        };
    }

    private static function logged(AbstractLoginRoute $route): CustomerSignInLog
    {
        return new CustomerSignInLog($route, new SignInLog(new RequestStack(new Request(clientIp: '203.0.113.7')), 256));
    }

    public function testAGoodSignInKeepsItsAnswerAndLeavesALine(): void
    {
        $answer = new ContextTokenResponse();
        $route = self::logged(self::route($answer));
        $given = null;

        $written = PhpStreams::during(static function () use ($route, &$given): void {
            $given = $route->login(new RequestDataBag(['email' => 'mia@example.test', 'password' => 'made-up']), new SalesChannelContext());
        });

        $this->assertSame($answer, $given);
        $this->assertSame(
            ['php://stderr' => "signin result=ok way=customer account=\"mia@example.test\" address=\"203.0.113.7\"\n"],
            $written
        );
    }

    public function testAWrongPasswordKeepsItsExceptionAndLeavesALine(): void
    {
        $wrong = new \RuntimeException('Invalid username and/or password.');
        $route = self::logged(self::route($wrong));
        $thrown = null;

        $written = PhpStreams::during(static function () use ($route, &$thrown): void {
            try {
                $route->login(new RequestDataBag(['username' => 'mia@example.test', 'password' => 'made-up']), new SalesChannelContext());
            } catch (\RuntimeException $exception) {
                $thrown = $exception;
            }
        });

        $this->assertSame($wrong, $thrown);
        $this->assertSame(
            ['php://stderr' => "signin result=failed way=customer account=\"mia@example.test\" address=\"203.0.113.7\"\n"],
            $written
        );
    }

    public function testALogThatRaisesStopsNoSignIn(): void
    {
        $answer = new ContextTokenResponse();
        $route = self::logged(self::route($answer));
        $given = null;

        PhpStreams::broken(static function () use ($route, &$given): void {
            $given = $route->login(new RequestDataBag(['email' => 'mia@example.test']), new SalesChannelContext());
        }, new \RuntimeException('made-up'));

        $this->assertSame($answer, $given);
    }

    public function testShopwareStillReachesTheRouteBehindTheLog(): void
    {
        $route = self::route(new ContextTokenResponse());

        $this->assertSame($route, self::logged($route)->getDecorated());
    }
}
