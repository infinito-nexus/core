<?php

declare(strict_types=1);

namespace App\InfinitoRbac;

use Shopware\Core\Checkout\Document\SalesChannel\AbstractDocumentRoute;
use Shopware\Core\Framework\DataAbstractionLayer\EntityRepository;
use Shopware\Core\Framework\DataAbstractionLayer\Search\Criteria;
use Shopware\Core\System\SalesChannel\SalesChannelContext;
use Symfony\Component\DependencyInjection\Attribute\Exclude;
use Symfony\Component\HttpFoundation\Request;
use Symfony\Component\HttpFoundation\Response;

#[Exclude]
final class DocumentSignInLog extends AbstractDocumentRoute
{
    public function __construct(
        private readonly AbstractDocumentRoute $decorated,
        private readonly SignInLog $log,
        private readonly EntityRepository $documents
    ) {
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

        return $this->log->guest($request, $route, fn (): bool => !$this->isOwn($documentId, $context));
    }

    /**
     * @return bool whether Shopware lets the visitor in without credentials: the order belongs to the customer who is signed in, or to a deleted one and nobody is signed in
     */
    private function isOwn(string $documentId, SalesChannelContext $context): bool
    {
        $criteria = (new Criteria([$documentId]))->addAssociation('order.orderCustomer');
        $document = $this->documents->search($criteria, $context->getContext())->getEntities()->first();

        $owner = $document?->getOrder()?->getOrderCustomer();

        return $owner !== null && $owner->getCustomerId() === $context->getCustomer()?->getId();
    }
}
