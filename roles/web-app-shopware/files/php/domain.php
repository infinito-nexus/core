<?php
/**
 * Required env, supplied by the calling task via `container exec -e KEY`:
 *   SHOP_URL  canonical URL the storefront answers on
 *
 * Output: "added <url>" or "unchanged"
 */

$url = rtrim(env('SHOP_URL'), '/');
$domains = dal('search', 'sales_channel_domain', []);

foreach ($domains as $domain) {
    if (str_starts_with(rtrim($domain['url'], '/') . '/', "{$url}/")) {
        echo "unchanged\n";
        exit(0);
    }
}

$storefronts = array_column(
    array_filter(
        dal('search', 'sales_channel', ['typeId' => Shopware\Core\Defaults::SALES_CHANNEL_TYPE_STOREFRONT]),
        static fn (array $channel): bool => $channel['active']
    ),
    'id'
);

foreach ($domains as $domain) {
    if (in_array($domain['salesChannelId'], $storefronts, true)) {
        dal('update', 'sales_channel', [
            'id' => $domain['salesChannelId'],
            'domains' => [[
                'url' => $url,
                'languageId' => $domain['languageId'],
                'currencyId' => $domain['currencyId'],
                'snippetSetId' => $domain['snippetSetId'],
            ]],
        ]);
        echo "added {$url}\n";
        exit(0);
    }
}

echo "unchanged\n";
