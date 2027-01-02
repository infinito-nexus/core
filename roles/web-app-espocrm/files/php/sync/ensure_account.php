<?php

declare(strict_types=1);

namespace Infinito\Espocrm\Sync;

use Espo\Core\Acl\Cache\Clearer;
use Espo\Core\Application;
use Espo\Core\InjectableFactory;
use Espo\Core\ORM\EntityManager;
use Espo\Core\Utils\Metadata;
use Espo\Entities\User;
use RuntimeException;
use Throwable;

/**
 * @param array<string, array{access: array<string, string>, fields: list<string>}> $records what the role may do, by kind of record
 * @param callable(string): list<string> $fieldsOf every field of a kind of record
 * @return array{data: object, fieldData: object} the values of a role in EspoCRM, every field it does not name closed
 */
function rights(array $records, callable $fieldsOf): array
{
    $closed = ['read' => 'no', 'edit' => 'no'];
    $fieldData = [];

    foreach ($records as $kind => ['fields' => $open]) {
        $unknown = array_diff($open, $fieldsOf($kind));

        if ($unknown !== []) {
            throw new RuntimeException("EspoCRM has no field " . implode(', ', $unknown) . " at $kind");
        }

        $fieldData[$kind] = (object) array_fill_keys(array_values(array_diff($fieldsOf($kind), $open)), $closed);
    }

    return ['data' => (object) array_column_of($records, 'access'), 'fieldData' => (object) $fieldData];
}

/**
 * @param array<string, array<string, mixed>> $rows
 * @return array<string, mixed> one column of the rows under their keys
 */
function array_column_of(array $rows, string $column): array
{
    return array_map(static fn (array $row): mixed => $row[$column], $rows);
}

/**
 * @param object $entity a record of EspoCRM
 * @param array<string, mixed> $values
 * @return bool whether the record was new or one of its values moved
 */
function differs(object $entity, array $values): bool
{
    foreach (array_keys($values) as $name) {
        if (!$entity->isNew() && str_ends_with($name, 'Ids')) {
            $entity->loadLinkMultipleField(substr($name, 0, -3));
        }
    }

    $stored = array_map(static fn (string $name): mixed => $entity->get($name), array_keys($values));

    return $entity->isNew() || json_encode($stored) !== json_encode(array_values($values));
}

/**
 * @param object $entityManager EspoCRM's entity manager
 * @param callable(string): list<string> $fieldsOf every field of a kind of record
 * @param array{userName: string, key: string, role: array{name: string, records: array<string, array{access: array<string, string>, fields: list<string>}>}} $order
 * @return bool whether anything changed
 */
function converge(object $entityManager, callable $fieldsOf, array $order): bool
{
    ['userName' => $userName, 'key' => $key, 'role' => $wanted] = $order;
    $changed = false;

    $user = $entityManager->getRDBRepository('User')->where(['userName' => $userName])->findOne()
        ?? $entityManager->getNewEntity('User');

    if (!$user->isNew() && $user->get('type') !== 'api') {
        throw new RuntimeException("the account $userName belongs to a person");
    }

    $role = $entityManager->getRDBRepository('Role')->where(['name' => $wanted['name']])->findOne()
        ?? $entityManager->getNewEntity('Role');
    $values = ['name' => $wanted['name'], ...rights($wanted['records'], $fieldsOf)];

    if (differs($role, $values)) {
        $role->set($values);
        $entityManager->saveEntity($role);
        $changed = true;
    }

    $values = [
        'userName' => $userName,
        'type' => 'api',
        'authMethod' => 'ApiKey',
        'apiKey' => $key,
        'isActive' => true,
        'rolesIds' => [$role->getId()],
        'teamsIds' => [],
    ];

    if (differs($user, $values)) {
        $user->set($values);
        $entityManager->saveEntity($user);
        $changed = true;
    }

    return $changed;
}

/**
 * Env, passed with `container exec -e <name>`:
 *   ESPOCRM_ROOT  EspoCRM directory, the one holding bootstrap.php
 *   ESPOCRM_SYNC  JSON, the order converge() documents
 *
 * Exit: 0 with {"changed": bool} on stdout, 1 with [FAIL] on stderr.
 */
function main(): int
{
    try {
        $order = json_decode((string) getenv('ESPOCRM_SYNC'), true, 512, JSON_THROW_ON_ERROR);
        $application = new Application();
        $application->setupSystemUser();
        $container = $application->getContainer();
        $metadata = $container->getByClass(Metadata::class);
        $changed = converge(
            $container->getByClass(EntityManager::class),
            static fn (string $kind): array => array_keys($metadata->get(['entityDefs', $kind, 'fields']) ?? []),
            $order
        );

        if ($changed) {
            $container->getByClass(InjectableFactory::class)->create(Clearer::class)->clearForAllInternalUsers();
        }
    } catch (Throwable $error) {
        fwrite(STDERR, '[FAIL] ' . $error->getMessage() . "\n");

        return 1;
    }

    echo json_encode(['changed' => $changed]) . "\n";

    return 0;
}

if (!debug_backtrace()) {
    require getenv('ESPOCRM_ROOT') . '/bootstrap.php';
    exit(main());
}
