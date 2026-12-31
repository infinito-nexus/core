<?php

declare(strict_types=1);

namespace Infinito\Espocrm\Administrator;

use Espo\Core\Application;
use Espo\Core\InjectableFactory;
use Espo\Core\ORM\EntityManager;
use Espo\Core\Utils\PasswordHash;
use Espo\Entities\User;
use RuntimeException;
use Throwable;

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
 * @param object $entityManager EspoCRM's entity manager
 * @param object $passwordHash EspoCRM's PasswordHash
 * @param string $adminType value of the column type an administrator carries
 * @param array<string, string> $env the variables main() documents
 * @return string the line main() reports
 */
function converge(object $entityManager, object $passwordHash, string $adminType, array $env): string
{
    $userName = required($env, 'ESPOCRM_ADMIN_USERNAME');
    $users = $entityManager->getRDBRepositoryByClass(User::class);

    $declared = $users->where(['userName' => $userName])->findOne();
    if ($declared?->isAdmin()) {
        return '[UNCHANGED] the declared administrator exists';
    }

    $formerUserName = required($env, 'ESPOCRM_FORMER_ADMIN_USERNAME');
    $administrators = iterator_to_array($users->where(['type' => $adminType])->find(), false);
    $installed = $users->where(['userName' => $formerUserName, 'type' => $adminType, 'isActive' => true])->findOne();

    if (!$declared && $installed && count($administrators) === 1) {
        $installed->setUserName($userName);
        $entityManager->saveEntity($installed);

        return '[CHANGED] the installed administrator was carried onto the declared username';
    }

    $closed = $entityManager->getTransactionManager()->run(
        function () use ($entityManager, $passwordHash, $users, $adminType, $declared, $userName, $formerUserName): bool {
            $administrator = $declared ?? $users->getNew();
            if (!$declared) {
                $administrator->setUserName($userName);
                $administrator->setLastName(ucfirst($userName));
            }
            $administrator->setType($adminType);
            $entityManager->saveEntity($administrator);

            if (!$users->where(['userName' => $userName, 'type' => $adminType, 'isActive' => true])->findOne()) {
                throw new RuntimeException(
                    "EspoCRM did not make '$userName' an administrator who can sign in; "
                    . 'when an account with that username is switched off, activate or rename it in EspoCRM, then deploy again'
                );
            }

            $former = $users->where(['userName' => $formerUserName])->findOne();
            if ($former) {
                $former->set('password', $passwordHash->hash(bin2hex(random_bytes(32))));
                $entityManager->saveEntity($former);
            }

            return $former !== null;
        }
    );

    $report = $declared
        ? '[CHANGED] the account with the declared username got the administrator right'
        : '[CHANGED] the declared administrator was created beside the existing accounts';

    return $closed
        ? "$report and '$formerUserName' got a random password"
        : "$report; no account is called '$formerUserName', so when an earlier release installed its administrator under "
            . 'another username, close that account in EspoCRM';
}

/**
 * Env, passed with `container exec -e <name>`:
 *   ESPOCRM_ROOT                   EspoCRM directory, the one holding bootstrap.php
 *   ESPOCRM_ADMIN_USERNAME         username the deployment declares
 *   ESPOCRM_FORMER_ADMIN_USERNAME  username the earlier release installed, gets a random password once another account is the declared administrator
 *
 * Exit: 0 with [CHANGED] or [UNCHANGED] on stdout, 1 with [FAIL] on stderr and no account touched.
 */
function main(): int
{
    try {
        $application = new Application();
        $application->setupSystemUser();
        $container = $application->getContainer();
        $report = converge(
            $container->getByClass(EntityManager::class),
            $container->getByClass(InjectableFactory::class)->create(PasswordHash::class),
            User::TYPE_ADMIN,
            getenv()
        );
    } catch (Throwable $error) {
        fwrite(STDERR, '[FAIL] ' . $error->getMessage() . "\n");

        return 1;
    }

    echo $report . "\n";

    return 0;
}

if (!debug_backtrace()) {
    require getenv('ESPOCRM_ROOT') . '/bootstrap.php';
    exit(main());
}
