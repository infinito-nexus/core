<?php

declare(strict_types=1);

namespace App\InfinitoRbac;

use Shopware\Core\Checkout\Customer\SalesChannel\AbstractLoginRoute;
use Shopware\Core\Framework\Validation\DataBag\RequestDataBag;
use Shopware\Core\System\SalesChannel\ContextTokenResponse;
use Shopware\Core\System\SalesChannel\SalesChannelContext;
use Symfony\Component\DependencyInjection\Attribute\Exclude;

#[Exclude]
final class CustomerSignInLog extends AbstractLoginRoute
{
    public function __construct(private readonly AbstractLoginRoute $decorated, private readonly SignInLog $log)
    {
    }

    public function getDecorated(): AbstractLoginRoute
    {
        return $this->decorated;
    }

    public function login(#[\SensitiveParameter] RequestDataBag $data, SalesChannelContext $context): ContextTokenResponse
    {
        $response = null;

        try {
            return $response = $this->decorated->login($data, $context);
        } finally {
            $this->log->write('customer', $data->get('email', $data->get('username')), $response !== null);
        }
    }
}
