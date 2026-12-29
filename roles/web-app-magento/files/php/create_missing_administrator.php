<?php

declare(strict_types=1);

namespace Infinito\Magento\Administrator;

use Magento\Framework\App\Area;
use Magento\Framework\App\Bootstrap;
use Magento\Framework\App\State;
use Magento\User\Model\UserFactory;
use RuntimeException;
use Throwable;

const DECLARED = [
    'username' => 'MAGENTO_ADMIN_USERNAME',
    'password' => 'MAGENTO_ADMIN_PASSWORD',
    'email' => 'MAGENTO_ADMIN_EMAIL',
    'firstname' => 'MAGENTO_ADMIN_FIRSTNAME',
    'lastname' => 'MAGENTO_ADMIN_LASTNAME',
];

/**
 * @param array<string, string> $env the variables main() documents
 */
function required(array $env, string $name): string
{
    if (($env[$name] ?? '') === '') {
        throw new RuntimeException("$name is empty");
    }

    return $env[$name];
}

/**
 * @param object $factory Magento's UserFactory
 * @param array<string, string> $env the variables main() documents
 * @return bool whether the declared administrator was created
 */
function createMissing(object $factory, array $env): bool
{
    if ($factory->create()->loadByUsername(required($env, DECLARED['username']))->getId()) {
        return false;
    }

    $formerUsername = required($env, 'MAGENTO_FORMER_ADMIN_USERNAME');
    $declared = array_map(fn (string $name): string => required($env, $name), DECLARED);

    $former = $factory->create()->loadByUsername($formerUsername);
    if (!$former->getId()) {
        throw new RuntimeException(
            "Magento has neither the declared administrator '{$declared['username']}' nor the former one '$formerUsername'; "
            . 'set services.magento.former_administrator of this application in the inventory to the administrator an earlier '
            . 'release installed, not to the account of a person, because it gets a random password'
        );
    }

    $roleId = (int) $former->getRole()->getId();
    if ($roleId === 0) {
        throw new RuntimeException("the former Magento administrator '$formerUsername' holds no role to hand over");
    }

    $resource = $former->getResource();
    $resource->beginTransaction();
    try {
        $created = $factory->create()->setData($declared + ['is_active' => 1])->setRoleId($roleId)->save();

        if ((int) $factory->create()->load($created->getId())->getRole()->getId() !== $roleId) {
            throw new RuntimeException("Magento did not grant the administrator role to '{$declared['username']}'");
        }

        $former->setPassword('a1' . bin2hex(random_bytes(32)))->save();
        $resource->commit();
    } catch (Throwable $error) {
        $resource->rollBack();
        throw $error;
    }

    return true;
}

/**
 * Env, passed with `container exec -e <name>`:
 *   MAGENTO_ROOT                   Magento base directory, the one holding app/bootstrap.php
 *   MAGENTO_FORMER_ADMIN_USERNAME  login the earlier release installed; hands its role over and gets a random password
 *
 * Env, from the PHP container's env file (templates/env.j2):
 *   MAGENTO_ADMIN_USERNAME   login the deployment declares
 *   MAGENTO_ADMIN_PASSWORD   password of that login
 *   MAGENTO_ADMIN_EMAIL      email address of that login
 *   MAGENTO_ADMIN_FIRSTNAME  first name of that login
 *   MAGENTO_ADMIN_LASTNAME   last name of that login
 *
 * Exit: 0 with [CHANGED] or [UNCHANGED] on stdout, 1 with [FAIL] on stderr and no account touched.
 */
function main(): int
{
    try {
        $objects = Bootstrap::create(BP, $_SERVER)->getObjectManager();
        $objects->get(State::class)->setAreaCode(Area::AREA_GLOBAL);
        $created = createMissing($objects->get(UserFactory::class), getenv());
    } catch (Throwable $error) {
        fwrite(STDERR, '[FAIL] ' . $error->getMessage() . "\n");

        return 1;
    }

    echo $created
        ? "[CHANGED] the declared Magento administrator was created and the password of the former one replaced\n"
        : "[UNCHANGED] the declared Magento administrator exists\n";

    return 0;
}

if (!debug_backtrace()) {
    require_once getenv('MAGENTO_ROOT') . '/app/bootstrap.php';
    exit(main());
}
