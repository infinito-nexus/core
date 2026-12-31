<?php

declare(strict_types=1);

namespace App\InfinitoRbac;

use Shopware\Core\Checkout\Document\SalesChannel\AbstractDocumentRoute;
use Shopware\Core\System\SalesChannel\SalesChannelContext;
use Symfony\Component\DependencyInjection\Attribute\Exclude;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;

#[Exclude]
final class DocumentSignInLog extends AbstractDocumentRoute
{
    public function __construct(private readonly AbstractDocumentRoute $decorated, private readonly SignInLog $log)
    {
    }

    public function getDecorated(): AbstractDocumentRoute
    {
        return $this->decorated;
    }

    public function download(
        string $documentId,
        Request $request,
        SalesChannelContext $context,
        string $deepLinkCode = '',
        ?string $fileType = null
    ): Response {
        $route = fn (): Response => $this->decorated->download($documentId, $request, $context, $deepLinkCode, $fileType);

        return $this->log->guest($request, $route, $context->getCustomer() !== null);
    }
}
