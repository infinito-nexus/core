<?php

declare(strict_types=1);

use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;

require_once __DIR__ . '/shopware_script.php';

final class DomainTest extends TestCase
{
    private const DAL = '/roles/web-app-shopware/files/php/dal.php';

    private const SCRIPT = '/roles/web-app-shopware/files/php/domain.php';

    private const URL = 'https://shop.example';

    private const STUB = <<<'PHP'
        <?php
        namespace Shopware\Core {
            final class Defaults
            {
                public const SALES_CHANNEL_TYPE_STOREFRONT = 'storefront-type';
            }
        }

        namespace {
            function dal(string $operation, string $entity, array $argument): array
            {
                $GLOBALS['CALLS'][] = [$operation, $entity, $argument];
                $rows = json_decode((string) getenv('STUB_ROWS'), true)[$entity];

                return $operation !== 'search' ? [] : array_values(array_filter(
                    $rows,
                    static fn (array $row): bool => array_intersect_key($row, $argument) == $argument
                ));
            }

            $GLOBALS['CALLS'] = [];
            register_shutdown_function(static function (): void {
                file_put_contents((string) getenv('STUB_LOG'), json_encode($GLOBALS['CALLS']));
            });
        }
        PHP;

    /**
     * @param string $url the stored URL
     * @param string $channel the id of the sales channel that holds it
     * @return array<string, string> the domain row
     */
    private static function domain(string $url, string $channel): array
    {
        return [
            'url' => $url,
            'salesChannelId' => $channel,
            'languageId' => "language of {$channel}",
            'currencyId' => "currency of {$channel}",
            'snippetSetId' => "snippets of {$channel}",
        ];
    }

    /**
     * @param list<array<string, string>> $domains the stored domain rows, oldest first
     * @return array{0: string, 1: list<array<string, mixed>>} stdout and the payload of every write
     */
    private function runScript(array $domains): array
    {
        $root = dirname(__DIR__, 6);
        $source = ShopwareScript::dal($root . self::DAL, ['dal']) . "\n" . (string) file_get_contents($root . self::SCRIPT);
        [$stdout, $stderr, $code, $calls] = ShopwareScript::stubbed('domain', self::STUB, $source, [
            'SHOP_URL' => self::URL,
            'STUB_ROWS' => (string) json_encode([
                'sales_channel_domain' => $domains,
                'sales_channel' => [
                    ['id' => 'headless', 'typeId' => 'api-type', 'active' => true],
                    ['id' => 'closed', 'typeId' => 'storefront-type', 'active' => false],
                    ['id' => 'shop', 'typeId' => 'storefront-type', 'active' => true],
                    ['id' => 'outlet', 'typeId' => 'storefront-type', 'active' => true],
                ],
            ]),
        ]);

        $this->assertSame(0, $code, $stderr);
        $writes = array_filter($calls, static fn (array $call): bool => $call[0] !== 'search');

        return [trim($stdout), array_values($writes)];
    }

    public function testTheOldestActiveStorefrontGetsTheUrlNoSalesChannelServes(): void
    {
        [$stdout, $writes] = $this->runScript([
            self::domain('default.headless0', 'headless'),
            self::domain('https://closed.example', 'closed'),
            self::domain('http://shop.onion', 'shop'),
            self::domain('https://outlet.example', 'outlet'),
        ]);

        $this->assertSame('added ' . self::URL, $stdout);
        $this->assertSame([['update', 'sales_channel', [
            'id' => 'shop',
            'domains' => [[
                'url' => self::URL,
                'languageId' => 'language of shop',
                'currencyId' => 'currency of shop',
                'snippetSetId' => 'snippets of shop',
            ]],
        ]]], $writes);
    }

    /**
     * @return array<string, array{0: list<array<string, string>>}> the stored domains per case
     */
    public static function nothingToAdd(): array
    {
        return [
            'the URL itself' => [[self::domain(self::URL . '/', 'shop')]],
            'one path per language' => [[self::domain(self::URL . '/de', 'shop'), self::domain(self::URL . '/en', 'shop')]],
            'the URL of a closed storefront' => [[self::domain('http://shop.onion', 'shop'), self::domain(self::URL, 'closed')]],
            'no storefront' => [[self::domain('default.headless0', 'headless')]],
        ];
    }

    #[DataProvider('nothingToAdd')]
    public function testNegativeControlNothingIsWritten(array $domains): void
    {
        $this->assertSame(['unchanged', []], $this->runScript($domains));
    }

    public function testAHostThatOnlyStartsAlikeDoesNotCountAsServed(): void
    {
        [$stdout] = $this->runScript([self::domain(self::URL . '.other', 'shop')]);

        $this->assertSame('added ' . self::URL, $stdout);
    }
}
