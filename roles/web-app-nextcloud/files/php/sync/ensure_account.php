<?php

declare(strict_types=1);

namespace Infinito\Nextcloud\Sync;

use OCP\IUserManager;
use OCP\Security\ISecureRandom;
use OCP\Server;
use RuntimeException;
use Throwable;

const OWN_ACCOUNTS = 'Database';
const PERMANENT = 1;
const NO_FILES = '0 B';

/**
 * @param object $tokens Nextcloud's store of app passwords
 * @param array{name: string, value: string} $wanted
 * @return bool whether the account did not hold exactly this app password under its name yet
 */
function ensure_token(object $tokens, string $uid, array $wanted): bool
{
    $held = array_filter($tokens->getTokenByUser($uid), static fn (object $token): bool => $token->getName() === $wanted['name']);

    try {
        $current = $tokens->getToken($wanted['value'])->getId();
    } catch (Throwable) {
        $current = null;
    }

    $stale = array_filter($held, static fn (object $token): bool => $token->getId() !== $current);

    foreach ($stale as $token) {
        $tokens->invalidateTokenById($uid, $token->getId());
    }

    if (count($held) > count($stale)) {
        return $stale !== [];
    }

    $tokens->generateToken($wanted['value'], $uid, $uid, null, $wanted['name'], PERMANENT);

    return true;
}

/**
 * The account gets a password nobody knows, so that only its app password opens it.
 *
 * @param object $users Nextcloud's user manager
 * @param object $tokens Nextcloud's store of app passwords
 * @param callable(): string $random a new password
 * @param array{uid: string, displayName: string, token: array{name: string, value: string}} $order
 * @return bool whether anything changed
 */
function converge(object $users, object $tokens, callable $random, array $order): bool
{
    ['uid' => $uid, 'displayName' => $displayName, 'token' => $token] = $order;
    $changed = false;
    $user = $users->get($uid);

    if ($user === null) {
        $user = $users->createUser($uid, $random());
        $changed = true;
    }

    if (!$user) {
        throw new RuntimeException("Nextcloud did not create the account $uid");
    }

    if ($user->getBackendClassName() !== OWN_ACCOUNTS) {
        throw new RuntimeException("the account $uid belongs to a person");
    }

    if ($user->getDisplayName() !== $displayName) {
        $user->setDisplayName($displayName);
        $changed = true;
    }

    if ($user->getQuota() !== NO_FILES) {
        $user->setQuota(NO_FILES);
        $changed = true;
    }

    return ensure_token($tokens, $uid, $token) || $changed;
}

/**
 * Env, passed with `container exec -e <name>`:
 *   NEXTCLOUD_ROOT         Nextcloud directory, the one holding lib/base.php
 *   NEXTCLOUD_INTEGRATION  JSON, the order converge() documents
 *
 * Exit: 0 with {"changed": bool} on stdout, 1 with [FAIL] on stderr.
 */
function main(): int
{
    try {
        $changed = converge(
            Server::get(IUserManager::class),
            Server::get('OC\Authentication\Token\IProvider'),
            static fn (): string => Server::get(ISecureRandom::class)->generate(64),
            json_decode((string) getenv('NEXTCLOUD_INTEGRATION'), true, 512, JSON_THROW_ON_ERROR)
        );
    } catch (Throwable $error) {
        fwrite(STDERR, '[FAIL] ' . $error->getMessage() . "\n");

        return 1;
    }

    echo json_encode(['changed' => $changed]) . "\n";

    return 0;
}

if (!debug_backtrace()) {
    define('OC_CONSOLE', 1);
    require getenv('NEXTCLOUD_ROOT') . '/lib/base.php';
    exit(main());
}
