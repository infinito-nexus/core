<?php

declare(strict_types=1);

namespace App\InfinitoRbac;

use Shopware\Core\Checkout\Order\SalesChannel\AbstractOrderRoute;
use Shopware\Core\Checkout\Order\SalesChannel\OrderRouteResponse;
use Shopware\Core\Framework\DataAbstractionLayer\Search\Criteria;
use Shopware\Core\System\SalesChannel\SalesChannelContext;
use Symfony\Component\DependencyInjection\Attribute\Exclude;
use Symfony\Component\HttpFoundation\Request;

#[Exclude]
final class GuestSignInLog extends AbstractOrderRoute
{
    public function __construct(private readonly AbstractOrderRoute $decorated, private readonly SignInLog $log)
    {
    }

    public function getDecorated(): AbstractOrderRoute
    {
        return $this->decorated;
    }

    public function load(Request $request, SalesChannelContext $context, Criteria $criteria): OrderRouteResponse
    {
        $route = fn (): OrderRouteResponse => $this->decorated->load($request, $context, $criteria);

        return $context->getCustomer() === null ? $this->log->guest($request, $route) : $route();
    }
}
