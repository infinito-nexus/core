<?php
// nocheck: mirrored-unit-test - boots the live EspoCRM application and writes its Role and User
// records; the ORM it drives exists only inside the running container
/**
 * Reconcile the restricted API user the Sellbird bridge of n8n writes through.
 *
 * Env:
 *   ESPOCRM_SELLBIRD_ROOT      EspoCRM directory, the one holding bootstrap.php
 *   ESPOCRM_SELLBIRD_USERNAME  user name of the API user
 *   ESPOCRM_SELLBIRD_ROLE      name of the role that grants Lead, Note and Meeting only
 *   ESPOCRM_SELLBIRD_API_KEY   API key n8n presents as X-Api-Key
 *
 * Exit: 0 with one CHANGED line per changed role or user, or UNCHANGED, on stdout;
 * 1 with [FAIL] on stderr.
 */

const SCOPES = ['Lead', 'Note', 'Meeting'];

const RECORD_PERMISSIONS = [
    'create' => 'yes',
    'read' => 'all',
    'edit' => 'all',
    'delete' => 'no',
    'stream' => 'no',
];

const ROLE_PERMISSIONS = [
    'assignmentPermission' => 'all',
    'userPermission' => 'no',
    'messagePermission' => 'no',
    'portalPermission' => 'no',
    'groupEmailAccountPermission' => 'no',
    'exportPermission' => 'no',
    'massUpdatePermission' => 'no',
    'dataPrivacyPermission' => 'no',
    'followerManagementPermission' => 'no',
    'auditPermission' => 'no',
    'mentionPermission' => 'no',
    'userCalendarPermission' => 'no',
];

function env_string(string $key): string
{
    $raw = getenv($key);

    if ($raw === false || $raw === '') {
        fwrite(STDERR, "[FAIL] {$key} is empty\n");
        exit(1);
    }

    return $raw;
}

function changed_save(\Espo\ORM\EntityManager $entityManager, $entity, array $values): bool
{
    $before = $entity->isNew() ? null : json_encode(array_map(fn ($key) => $entity->get($key), array_keys($values)));
    $entity->set($values);
    $after = json_encode(array_map(fn ($key) => $entity->get($key), array_keys($values)));

    if ($before === $after) {
        return false;
    }

    $entityManager->saveEntity($entity);

    return true;
}

$root = env_string('ESPOCRM_SELLBIRD_ROOT');
$username = env_string('ESPOCRM_SELLBIRD_USERNAME');
$roleName = env_string('ESPOCRM_SELLBIRD_ROLE');
$apiKey = env_string('ESPOCRM_SELLBIRD_API_KEY');

chdir($root);
require $root . '/bootstrap.php';

$app = new \Espo\Core\Application();
$app->setupSystemUser();

$container = $app->getContainer();
$entityManager = $container->getByClass(\Espo\Core\ORM\EntityManager::class);
$aclCacheClearer = $container->get('injectableFactory')->create('\Espo\Core\Acl\Cache\Clearer');

$lines = [];

$role = $entityManager->getRDBRepository('Role')->where(['name' => $roleName])->findOne()
    ?? $entityManager->getNewEntity('Role');
$data = [];

foreach (SCOPES as $scope) {
    $data[$scope] = RECORD_PERMISSIONS;
}

if (changed_save($entityManager, $role, ['name' => $roleName, 'data' => (object) $data, 'fieldData' => (object) []] + ROLE_PERMISSIONS)) {
    $lines[] = "CHANGED role {$roleName}";
}

$user = $entityManager->getRDBRepository('User')->where(['userName' => $username])->findOne()
    ?? $entityManager->getNewEntity('User');

if (!$user->isNew()) {
    $user->loadLinkMultipleField('roles');
}

if (changed_save($entityManager, $user, [
    'userName' => $username,
    'type' => 'api',
    'authMethod' => 'ApiKey',
    'apiKey' => $apiKey,
    'isActive' => true,
    'rolesIds' => [$role->getId()],
    'teamsIds' => [],
])) {
    $aclCacheClearer->clearForUser($user);
    $lines[] = "CHANGED user {$username}";
}

echo ($lines === [] ? 'UNCHANGED' : implode("\n", $lines)) . "\n";
