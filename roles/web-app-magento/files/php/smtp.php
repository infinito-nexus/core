<?php

declare(strict_types=1);

namespace Infinito\Magento\Smtp;

use Magento\Framework\App\Area;
use Magento\Framework\App\Bootstrap;
use Magento\Framework\App\Cache\Manager as CacheManager;
use Magento\Framework\App\Config\ConfigResource\ConfigInterface as ConfigWriter;
use Magento\Framework\App\Config\ScopeConfigInterface;
use Magento\Framework\App\ResourceConnection;
use Magento\Framework\App\State;
use Magento\Framework\DB\Adapter\AdapterInterface;
use Magento\Framework\Encryption\EncryptorInterface;
use Throwable;

const PASSWORD = 'system/smtp/password';
const IDENTITIES = ['general', 'sales', 'support', 'custom1', 'custom2'];

interface Config
{
    /**
     * @return string|null the stored default-scope value, null when the row is absent
     */
    public function stored(string $path): ?string;

    public function save(string $path, string $value): void;

    public function delete(string $path): void;

    public function encrypt(string $value): string;

    public function decrypt(string $value): string;

    public function cleanCache(): void;
}

final class MagentoConfig implements Config
{
    private AdapterInterface $connection;

    private string $table;

    private ConfigWriter $writer;

    private EncryptorInterface $encryptor;

    private CacheManager $cache;

    public function __construct(object $objects)
    {
        $resource = $objects->get(ResourceConnection::class);
        $this->connection = $resource->getConnection();
        $this->table = $resource->getTableName('core_config_data');
        $this->writer = $objects->get(ConfigWriter::class);
        $this->encryptor = $objects->get(EncryptorInterface::class);
        $this->cache = $objects->get(CacheManager::class);
    }

    public function stored(string $path): ?string
    {
        $value = $this->connection->fetchOne(
            $this->connection->select()->from($this->table, 'value')
                ->where('path = ?', $path)
                ->where('scope = ?', ScopeConfigInterface::SCOPE_TYPE_DEFAULT)
                ->where('scope_id = ?', 0)
        );

        return $value === false ? null : (string) $value;
    }

    public function save(string $path, string $value): void
    {
        $this->writer->saveConfig($path, $value, ScopeConfigInterface::SCOPE_TYPE_DEFAULT, 0);
    }

    public function delete(string $path): void
    {
        $this->writer->deleteConfig($path, ScopeConfigInterface::SCOPE_TYPE_DEFAULT, 0);
    }

    public function encrypt(string $value): string
    {
        return $this->encryptor->encrypt($value);
    }

    public function decrypt(string $value): string
    {
        return $this->encryptor->decrypt($value);
    }

    public function cleanCache(): void
    {
        $this->cache->clean(['config']);
    }
}

/**
 * @param array<string, string> $env the SMTP_* variables main() documents
 * @return bool whether a row was written or deleted
 */
function converge(Config $config, array $env): bool
{
    $relay = ($env['SMTP_HOST'] ?? '') !== '';
    $wanted = [
        'system/smtp/disable' => '0',
        'system/smtp/transport' => 'smtp',
        'system/smtp/host' => $env['SMTP_HOST'] ?? '',
        'system/smtp/port' => $env['SMTP_PORT'] ?? '',
        'system/smtp/username' => $env['SMTP_USER'] ?? '',
        PASSWORD => $env['SMTP_PASSWORD'] ?? '',
        'system/smtp/auth' => $env['SMTP_AUTH'] ?? '',
        'system/smtp/ssl' => $env['SMTP_SSL'] ?? '',
    ];
    foreach (IDENTITIES as $identity) {
        $wanted["trans_email/ident_{$identity}/email"] = $env['SMTP_FROM'] ?? '';
    }

    $changed = false;
    foreach ($wanted as $path => $value) {
        $present = $config->stored($path);
        if (!$relay) {
            if ($present !== null) {
                $config->delete($path);
                $changed = true;
            }
            continue;
        }
        $current = $path === PASSWORD && $present !== null ? $config->decrypt($present) : $present;
        if ($current !== $value) {
            $config->save($path, $path === PASSWORD ? $config->encrypt($value) : $value);
            $changed = true;
        }
    }

    $config->cleanCache();

    return $changed;
}

/**
 * Env, from the PHP container's env file (templates/env.j2):
 *   SMTP_HOST      relay host; empty or unset withdraws every row this script owns
 *   SMTP_PORT      relay port
 *   SMTP_USER      SMTP login
 *   SMTP_PASSWORD  SMTP password, stored through Magento's encryptor
 *   SMTP_AUTH      none | plain | login
 *   SMTP_SSL       none | ssl | tls
 *   SMTP_FROM      sender address of every store email identity; the provider rejects any other sender for SMTP_USER
 *
 * Exit: 0 with changed or unchanged on stdout, 1 with [FAIL] on stderr.
 */
function main(): int
{
    try {
        $objects = Bootstrap::create(BP, $_SERVER)->getObjectManager();
        $objects->get(State::class)->setAreaCode(Area::AREA_ADMINHTML);
        $changed = converge(new MagentoConfig($objects), getenv());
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
