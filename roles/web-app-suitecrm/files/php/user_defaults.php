<?php

/**
 * Give every account without a preference of its own a finished login wizard and the time zone of the host.
 * SuiteCRM reads `default_<name>` of its configuration for a global preference the account does not hold.
 *
 * Env of the container, baked into the image:
 *   SUITECRM_APP_DIR   application root
 *
 * Env passed with `container exec -e <name>`:
 *   SUITECRM_DEFAULT_TIMEZONE   IANA name
 *
 * Exit: 0 with [CHANGED] or [UNCHANGED] on stdout, 1 with [FAIL] on stderr when a default is missing afterwards.
 */

declare(strict_types=1);

namespace Infinito\SuiteCrm\UserDefaults;

use Configurator;
use DateTimeZone;

/**
 * @return array{0: int, 1: string} exit code and the [CHANGED], [UNCHANGED] or [FAIL] line
 */
function ensure(string $timezone): array
{
    if (!in_array($timezone, timezone_identifiers_list(DateTimeZone::ALL_WITH_BC), true)) {
        return [1, "[FAIL] '{$timezone}' is no time zone"];
    }

    $wanted = ['default_ut' => '1', 'default_timezone' => $timezone];
    $configurator = new Configurator();
    if (array_intersect_key($configurator->config, $wanted) == $wanted) {
        return [0, '[UNCHANGED] the defaults of the accounts are set'];
    }

    $configurator->config = array_merge($configurator->config, $wanted);
    $configurator->handleOverride();
    if (array_diff_assoc($wanted, $configurator->readOverride()) !== []) {
        return [1, '[FAIL] config_override.php does not hold the defaults of the accounts'];
    }

    return [0, '[CHANGED] accounts start with a finished login wizard and the time zone of the host'];
}

if (!debug_backtrace()) {
    chdir(getenv('SUITECRM_APP_DIR') . '/public/legacy');
    $_SERVER['PHP_SELF'] = 'user_defaults.php';
    define('sugarEntry', true);
    require_once 'include/entryPoint.php';
    require_once 'modules/Configurator/Configurator.php';

    [$code, $line] = ensure((string) getenv('SUITECRM_DEFAULT_TIMEZONE'));
    file_put_contents($code === 0 ? 'php://stdout' : 'php://stderr', $line . "\n");
    exit($code);
}
