<?php

declare(strict_types=1);

final class SugarConfig
{
    private array $values = [];

    private static ?self $instance = null;

    public static function getInstance(): self
    {
        return self::$instance ??= new self();
    }

    public function get(string $key): mixed
    {
        return $this->values[$key] ??= $GLOBALS['sugar_config'][$key];
    }

    public function clearCache(string $key): void
    {
        unset($this->values[$key]);
    }
}

final class AuthenticationController
{
    public static function isInsecureApiAuthAllowed(): bool
    {
        return (bool) SugarConfig::getInstance()->get('allow_insecure_api_auth');
    }
}

/**
 * @param object $log the sign-in log whose hook runs when SuiteCRM loads the account
 */
function validate_user(object $log, object $account): bool
{
    $log->legacyAccount($account);

    return empty($account->factor_auth) || AuthenticationController::isInsecureApiAuthAllowed();
}
