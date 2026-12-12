<?php
// nocheck: mirrored-unit-test - boots Magento through app/bootstrap.php and writes core_config_data rows through Magento's own config writer and encryptor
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

declare(strict_types=1);

use Magento\Framework\App\Area;
use Magento\Framework\App\Bootstrap;
use Magento\Framework\App\Cache\Manager as CacheManager;
use Magento\Framework\App\Config\ConfigResource\ConfigInterface as ConfigWriter;
use Magento\Framework\App\Config\ScopeConfigInterface;
use Magento\Framework\App\ResourceConnection;
use Magento\Framework\App\State;
use Magento\Framework\Encryption\EncryptorInterface;

const PASSWORD = 'system/smtp/password';
const IDENTITIES = ['general', 'sales', 'support', 'custom1', 'custom2'];

require_once '/var/www/html/app/bootstrap.php';

try {
    $objects = Bootstrap::create(BP, $_SERVER)->getObjectManager();
    $objects->get(State::class)->setAreaCode(Area::AREA_ADMINHTML);

    $resource = $objects->get(ResourceConnection::class);
    $connection = $resource->getConnection();
    $table = $resource->getTableName('core_config_data');
    $writer = $objects->get(ConfigWriter::class);
    $encryptor = $objects->get(EncryptorInterface::class);

    $stored = static function (string $path) use ($connection, $table): ?string {
        $value = $connection->fetchOne(
            $connection->select()->from($table, 'value')
                ->where('path = ?', $path)
                ->where('scope = ?', ScopeConfigInterface::SCOPE_TYPE_DEFAULT)
                ->where('scope_id = ?', 0)
        );

        return $value === false ? null : (string) $value;
    };

    $relay = (string) getenv('SMTP_HOST') !== '';
    $wanted = [
        'system/smtp/disable' => '0',
        'system/smtp/transport' => 'smtp',
        'system/smtp/host' => (string) getenv('SMTP_HOST'),
        'system/smtp/port' => (string) getenv('SMTP_PORT'),
        'system/smtp/username' => (string) getenv('SMTP_USER'),
        PASSWORD => (string) getenv('SMTP_PASSWORD'),
        'system/smtp/auth' => (string) getenv('SMTP_AUTH'),
        'system/smtp/ssl' => (string) getenv('SMTP_SSL'),
    ];
    foreach (IDENTITIES as $identity) {
        $wanted["trans_email/ident_{$identity}/email"] = (string) getenv('SMTP_FROM');
    }

    $changed = false;
    foreach ($wanted as $path => $value) {
        $present = $stored($path);
        if (!$relay) {
            if ($present !== null) {
                $writer->deleteConfig($path, ScopeConfigInterface::SCOPE_TYPE_DEFAULT, 0);
                $changed = true;
            }
            continue;
        }
        $current = $path === PASSWORD && $present !== null ? $encryptor->decrypt($present) : $present;
        if ($current !== $value) {
            $writer->saveConfig(
                $path,
                $path === PASSWORD ? $encryptor->encrypt($value) : $value,
                ScopeConfigInterface::SCOPE_TYPE_DEFAULT,
                0
            );
            $changed = true;
        }
    }

    if ($changed) {
        $objects->get(CacheManager::class)->clean(['config']);
    }
} catch (Throwable $error) {
    fwrite(STDERR, '[FAIL] ' . $error->getMessage() . "\n");
    exit(1);
}

echo $changed ? "changed\n" : "unchanged\n";
