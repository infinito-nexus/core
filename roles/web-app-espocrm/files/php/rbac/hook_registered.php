<?php
// nocheck: mirrored-unit-test - requires /var/www/html/bootstrap.php at the top level
// and reads the live metadata EspoCRM's sign-in hook manager resolves
/**
 * Env (from the container):
 *   ESPOCRM_RBAC_LDAP_HOOK_CLASS  class the role-group module registers as an onSuccess sign-in hook
 *
 * Exit: 0 with [OK] on stdout, 1 with [FAIL] on stderr.
 */

require "/var/www/html/bootstrap.php";

$hookClass = getenv('ESPOCRM_RBAC_LDAP_HOOK_CLASS');

if ($hookClass === false || $hookClass === '') {
    fwrite(STDERR, "[FAIL] ESPOCRM_RBAC_LDAP_HOOK_CLASS is empty\n");
    exit(1);
}

$app = new \Espo\Core\Application();
$hooks = $app->getContainer()->get('metadata')->get(['app', 'authentication', 'onSuccessHookClassNameList']) ?? [];

if (!in_array($hookClass, $hooks, true)) {
    fwrite(STDERR, sprintf(
        "[FAIL] the metadata registers the onSuccess sign-in hooks %s without %s,"
            . " so an LDAP sign-in never applies the teams of its role groups\n",
        json_encode($hooks),
        $hookClass
    ));
    exit(1);
}

if (!is_subclass_of($hookClass, \Espo\Core\Authentication\Hook\OnResult::class)) {
    fwrite(STDERR, "[FAIL] {$hookClass} is registered but does not load as an onSuccess sign-in hook\n");
    exit(1);
}

echo "[OK] the metadata registers {$hookClass} as an onSuccess sign-in hook\n";
