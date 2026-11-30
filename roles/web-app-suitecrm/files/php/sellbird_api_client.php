<?php
// nocheck: mirrored-unit-test - opens a connection to the live SuiteCRM database and rewrites
// its ACL role, API user and OAuth2 client rows; running it against that database is the whole behaviour
/**
 * Reconcile the restricted API client the Sellbird bridge of n8n writes through: one user, one
 * ACL role that enables Leads, Notes and Meetings and disables every other module, and one
 * OAuth2 client-credentials client acting as that user.
 *
 * Env of the container, from templates/env.j2:
 *   SUITECRM_DB_HOST, SUITECRM_DB_PORT, SUITECRM_DB_NAME, SUITECRM_DB_USER,
 *   SUITECRM_DB_PASSWORD
 *
 * Env passed with `container exec -e <name>`:
 *   SUITECRM_SELLBIRD_USERNAME       user name of the API user
 *   SUITECRM_SELLBIRD_ROLE           name of the ACL role
 *   SUITECRM_SELLBIRD_CLIENT_ID      id of the OAuth2 client n8n authenticates as
 *   SUITECRM_SELLBIRD_CLIENT_SECRET  its secret; stored as the sha256 SuiteCRM compares
 *
 * Exit: 0 with one CHANGED line per changed row set, or UNCHANGED, on stdout; 1 with [FAIL]
 * on stderr.
 */

declare(strict_types=1);

const MODULES = ['Leads', 'Notes', 'Meetings'];
const ACL_ALLOW_ALL = 90;
const ACL_ALLOW_ENABLED = 89;
const ACL_ALLOW_DISABLED = -98;
const ACL_ALLOW_NONE = -99;
const GRANTED = ['access' => ACL_ALLOW_ENABLED, 'view' => ACL_ALLOW_ALL, 'list' => ACL_ALLOW_ALL, 'edit' => ACL_ALLOW_ALL];

function required(string $name): string
{
    $value = getenv($name);
    if ($value === false || $value === '') {
        fwrite(STDERR, "[FAIL] $name is empty\n");
        exit(1);
    }

    return $value;
}

function uuid(): string
{
    $bytes = random_bytes(16);
    $bytes[6] = chr((ord($bytes[6]) & 0x0f) | 0x40);
    $bytes[8] = chr((ord($bytes[8]) & 0x3f) | 0x80);

    return vsprintf('%s%s-%s-%s-%s-%s%s%s', str_split(bin2hex($bytes), 4));
}

function access_for(string $module, string $action): int
{
    if (!in_array($module, MODULES, true)) {
        return $action === 'access' ? ACL_ALLOW_DISABLED : ACL_ALLOW_NONE;
    }

    return GRANTED[$action] ?? ACL_ALLOW_NONE;
}

function row_id(PDO $pdo, string $sql, array $params): ?string
{
    $statement = $pdo->prepare($sql);
    $statement->execute($params);
    $id = $statement->fetchColumn();

    return $id === false ? null : (string) $id;
}

$username = required('SUITECRM_SELLBIRD_USERNAME');
$roleName = required('SUITECRM_SELLBIRD_ROLE');
$clientId = required('SUITECRM_SELLBIRD_CLIENT_ID');
$secretHash = hash('sha256', required('SUITECRM_SELLBIRD_CLIENT_SECRET'));

$dsn = sprintf(
    'mysql:host=%s;port=%s;dbname=%s',
    required('SUITECRM_DB_HOST'),
    required('SUITECRM_DB_PORT'),
    required('SUITECRM_DB_NAME')
);

$lines = [];

try {
    $pdo = new PDO(
        $dsn,
        required('SUITECRM_DB_USER'),
        required('SUITECRM_DB_PASSWORD'),
        [PDO::ATTR_ERRMODE => PDO::ERRMODE_EXCEPTION]
    );
    $pdo->beginTransaction();

    $userId = row_id($pdo, 'SELECT id FROM users WHERE user_name = ? AND deleted = 0', [$username]);
    if ($userId === null) {
        $userId = uuid();
        $pdo->prepare(
            "INSERT INTO users (id, user_name, user_hash, last_name, status, is_admin, is_group, portal_only,
             external_auth_only, deleted, date_entered, date_modified)
             VALUES (?, ?, ?, 'Sellbird Bridge', 'Active', 0, 0, 0, 0, 0, NOW(), NOW())"
        )->execute([$userId, $username, password_hash(bin2hex(random_bytes(32)), PASSWORD_BCRYPT)]);
        $lines[] = "CHANGED user {$username}";
    } else {
        $demote = $pdo->prepare("UPDATE users SET is_admin = 0, status = 'Active' WHERE id = ? AND (is_admin <> 0 OR status <> 'Active')");
        $demote->execute([$userId]);
        if ($demote->rowCount() > 0) {
            $lines[] = "CHANGED user {$username}";
        }
    }

    $roleId = row_id($pdo, 'SELECT id FROM acl_roles WHERE name = ? AND deleted = 0', [$roleName]);
    if ($roleId === null) {
        $roleId = uuid();
        $pdo->prepare(
            "INSERT INTO acl_roles (id, name, description, deleted, date_entered, date_modified)
             VALUES (?, ?, 'Sellbird bridge: Leads, Notes and Meetings only', 0, NOW(), NOW())"
        )->execute([$roleId, $roleName]);
        $lines[] = "CHANGED role {$roleName}";
    }

    $actions = $pdo->query("SELECT id, name, category FROM acl_actions WHERE acltype = 'module' AND deleted = 0")
        ->fetchAll(PDO::FETCH_ASSOC);
    $current = $pdo->prepare('SELECT id, access_override FROM acl_roles_actions WHERE role_id = ? AND action_id = ? AND deleted = 0');
    $insert = $pdo->prepare('INSERT INTO acl_roles_actions (id, role_id, action_id, access_override, date_modified, deleted) VALUES (?, ?, ?, ?, NOW(), 0)');
    $update = $pdo->prepare('UPDATE acl_roles_actions SET access_override = ?, date_modified = NOW() WHERE id = ?');
    $overrides = 0;

    foreach ($actions as $action) {
        $wanted = access_for((string) $action['category'], (string) $action['name']);
        $current->execute([$roleId, $action['id']]);
        $row = $current->fetch(PDO::FETCH_ASSOC);
        if ($row === false) {
            $insert->execute([uuid(), $roleId, $action['id'], $wanted]);
            $overrides++;
        } elseif ((int) $row['access_override'] !== $wanted) {
            $update->execute([$wanted, $row['id']]);
            $overrides++;
        }
    }

    if ($overrides > 0) {
        $lines[] = "CHANGED role {$roleName} {$overrides} actions";
    }

    if (row_id($pdo, 'SELECT id FROM acl_roles_users WHERE role_id = ? AND user_id = ? AND deleted = 0', [$roleId, $userId]) === null) {
        $pdo->prepare('INSERT INTO acl_roles_users (id, role_id, user_id, date_modified, deleted) VALUES (?, ?, ?, NOW(), 0)')
            ->execute([uuid(), $roleId, $userId]);
        $lines[] = "CHANGED role {$roleName} member {$username}";
    }

    $client = $pdo->prepare('SELECT secret, assigned_user_id FROM oauth2clients WHERE id = ? AND deleted = 0');
    $client->execute([$clientId]);
    $existing = $client->fetch(PDO::FETCH_ASSOC);
    if ($existing === false) {
        $pdo->prepare(
            "INSERT INTO oauth2clients (id, name, secret, is_confidential, allowed_grant_type, assigned_user_id, deleted,
             date_entered, date_modified)
             VALUES (?, 'Sellbird bridge (n8n)', ?, 1, 'client_credentials', ?, 0, NOW(), NOW())"
        )->execute([$clientId, $secretHash, $userId]);
        $lines[] = "CHANGED client {$clientId}";
    } elseif ($existing['secret'] !== $secretHash || $existing['assigned_user_id'] !== $userId) {
        $pdo->prepare('UPDATE oauth2clients SET secret = ?, assigned_user_id = ?, date_modified = NOW() WHERE id = ?')
            ->execute([$secretHash, $userId, $clientId]);
        $lines[] = "CHANGED client {$clientId}";
    }

    $pdo->commit();
} catch (Throwable $error) {
    fwrite(STDERR, '[FAIL] ' . $error->getMessage() . "\n");
    exit(1);
}

echo ($lines === [] ? 'UNCHANGED' : implode("\n", $lines)) . "\n";
