<?php

/**
 * Env of the container, baked into the image:
 *   SUITECRM_APP_DIR   application root
 *
 * Exit: 0 with [CHANGED] or [UNCHANGED] on stdout, 1 with [FAIL] on stderr when a hook is missing afterwards.
 */

declare(strict_types=1);

namespace Infinito\SuiteCrm\SigninLogHooks;

use LogicHook;

const HOOKS = [
    ['Users', 'after_retrieve', 'legacyAccount'],
    ['Users', 'before_login', 'legacyAttempt'],
    ['Users', 'login_failed', 'legacyFailure'],
    ['Users', 'after_login', 'legacySuccess'],
    ['', 'after_entry_point', 'legacyHeaderPassword'],
    ['', 'server_round_trip', 'legacyFinish'],
];

/**
 * @param list<mixed> $entry
 */
function registered(string $module, string $event, array $entry): bool
{
    return in_array($entry, (new LogicHook())->loadHooks($module)[$event] ?? [], true);
}

/**
 * @return array{0: int, 1: string} exit code and the [CHANGED], [UNCHANGED] or [FAIL] line
 */
function ensure(): array
{
    $changed = false;

    foreach (HOOKS as [$module, $event, $method]) {
        $entry = [1, 'Sign-in log', '../../extensions/Iam/backend/Security/SigninLog.php', 'App\Extension\Iam\backend\Security\SigninLog', $method];
        if (registered($module, $event, $entry)) {
            continue;
        }
        check_logic_hook_file($module, $event, $entry);
        clearstatcache();
        if (!registered($module, $event, $entry)) {
            return [1, "[FAIL] the {$event} hook of the sign-in log is not registered"];
        }
        $changed = true;
    }

    return [0, $changed ? '[CHANGED] the sign-in log is registered with the legacy hooks' : '[UNCHANGED] the sign-in log is already registered'];
}

if (!debug_backtrace()) {
    chdir(getenv('SUITECRM_APP_DIR') . '/public/legacy');
    $_SERVER['PHP_SELF'] = 'signin_log_hooks.php';
    define('sugarEntry', true);
    require_once 'include/entryPoint.php';

    [$code, $line] = ensure();
    file_put_contents($code === 0 ? 'php://stdout' : 'php://stderr', $line . "\n");
    exit($code);
}
