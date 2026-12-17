<?php

declare(strict_types=1);

namespace Infinito\Magento\Captcha;

use Magento\Framework\App\Area;
use Magento\Framework\App\Bootstrap;
use Magento\Framework\App\Cache\Manager as CacheManager;
use Magento\Framework\App\Config\ConfigResource\ConfigInterface as ConfigWriter;
use Magento\Framework\App\Config\ScopeConfigInterface;
use Magento\Framework\App\State;
use RuntimeException;
use Throwable;

const FORMS = 'admin/captcha/forms';
const RESET = 'backend_forgotpassword';

interface Config
{
    /**
     * @return string the effective default-scope admin/captcha/forms value, comma separated
     */
    public function forms(): string;

    public function save(string $forms): void;

    public function cleanCache(): void;
}

final class MagentoConfig implements Config
{
    private ScopeConfigInterface $scope;

    private ConfigWriter $writer;

    private CacheManager $cache;

    public function __construct(object $objects)
    {
        $this->scope = $objects->get(ScopeConfigInterface::class);
        $this->writer = $objects->get(ConfigWriter::class);
        $this->cache = $objects->get(CacheManager::class);
    }

    public function forms(): string
    {
        return (string) $this->scope->getValue(FORMS);
    }

    public function save(string $forms): void
    {
        $this->writer->saveConfig(FORMS, $forms, ScopeConfigInterface::SCOPE_TYPE_DEFAULT, 0);
    }

    public function cleanCache(): void
    {
        $this->cache->clean(['config']);
    }
}

/**
 * @param string $current the effective admin/captcha/forms value, comma separated
 * @param bool $sso whether the oauth2-proxy gates the vhost
 * @return string $current without the admin forgot-password form when $sso, else $current with it
 */
function forms(string $current, bool $sso): string
{
    $listed = $current === '' ? [] : explode(',', $current);
    if ($sso) {
        return implode(',', array_diff($listed, [RESET]));
    }

    return in_array(RESET, $listed, true) ? $current : implode(',', [...$listed, RESET]);
}

/**
 * @param bool $sso whether the oauth2-proxy gates the vhost
 * @return bool whether admin/captcha/forms was written
 */
function converge(Config $config, bool $sso): bool
{
    $current = $config->forms();
    $wanted = forms($current, $sso);
    if ($wanted === $current) {
        return false;
    }
    $config->save($wanted);
    $config->cleanCache();

    return true;
}

/**
 * Env:
 *   MAGENTO_SSO_ENABLED  "true" drops the admin forgot-password form from the CAPTCHA forms, "false" keeps it listed
 *
 * Exit: 0 with changed or unchanged on stdout, 1 with [FAIL] on stderr.
 */
function main(): int
{
    try {
        $sso = match (getenv('MAGENTO_SSO_ENABLED')) {
            'true' => true,
            'false' => false,
            default => throw new RuntimeException('MAGENTO_SSO_ENABLED must be "true" or "false"'),
        };
        $objects = Bootstrap::create(BP, $_SERVER)->getObjectManager();
        $objects->get(State::class)->setAreaCode(Area::AREA_ADMINHTML);
        $changed = converge(new MagentoConfig($objects), $sso);
    } catch (Throwable $error) {
        fwrite(STDERR, '[FAIL] ' . $error->getMessage() . "\n");

        return 1;
    }

    echo $changed ? "changed\n" : "unchanged\n";

    return 0;
}

if (!debug_backtrace()) {
    require_once '/var/www/html/app/bootstrap.php';
    exit(main());
}
