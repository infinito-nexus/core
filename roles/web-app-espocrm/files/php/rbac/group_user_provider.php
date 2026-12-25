<?php

namespace Espo\Modules\InfinitoRbac\Classes\Oidc;

use Espo\Core\Acl\Cache\Clearer as AclCacheClearer;
use Espo\Core\Authentication\Oidc\UserProvider;
use Espo\Core\Authentication\Oidc\UserProvider\DefaultUserProvider;
use Espo\Core\Authentication\Oidc\UserProvider\Sync;
use Espo\Core\Authentication\Oidc\UserProvider\UserInfo;
use Espo\Core\Authentication\Oidc\UserProvider\UserRepository;
use Espo\Core\Utils\Config;
use Espo\Core\Utils\Log;
use Espo\Entities\User;
use Espo\ORM\EntityManager;

/**
 * OIDC user provider that admits only members of a declared role group and leaves an account the
 * teams no role group grants.
 *
 * Config (written by files/php/seed/rbac.php):
 *   oidcTeamsIds                     ids of the teams the role groups grant
 *   oidcGroupClaim                   name of the groups claim
 *   oidcUsernameClaim                name of the username claim
 *   infinitoOidcAllowedGroups        group paths whose members may sign in
 *   infinitoOidcAdministratorGroups  group paths whose members are EspoCRM administrators
 *   infinitoOidcProtectedUsers       usernames that sign in and keep their type regardless of groups
 */
class GroupUserProvider implements UserProvider
{
    public function __construct(
        private DefaultUserProvider $defaultUserProvider,
        private UserRepository $userRepository,
        private EntityManager $entityManager,
        private Sync $sync,
        private Config $config,
        private AclCacheClearer $aclCacheClearer,
        private Log $log,
    ) {}

    public function get(UserInfo $userInfo): ?User
    {
        $username = $this->username($userInfo);
        $groups = $this->strings($userInfo->get((string) $this->config->get('oidcGroupClaim')));
        $protected = $username !== '' && in_array($username, $this->configList('infinitoOidcProtectedUsers'), true);

        if (!$protected && array_intersect($groups, $this->configList('infinitoOidcAllowedGroups')) === []) {
            $this->log->info("Oidc: user `{$username}` holds no role group of this application, refused.");
            $this->demote($username === '' ? null : $this->userRepository->findByUsername($username));

            return null;
        }

        $user = $this->signIn($username, $userInfo);

        if ($user !== null && !$protected) {
            $isAdministrator = array_intersect($groups, $this->configList('infinitoOidcAdministratorGroups')) !== [];
            $this->assignType($user, $isAdministrator ? User::TYPE_ADMIN : User::TYPE_REGULAR);
        }

        return $user;
    }

    private function username(UserInfo $userInfo): string
    {
        $raw = $userInfo->get((string) $this->config->get('oidcUsernameClaim'));

        return is_string($raw) && $raw !== '' ? $this->sync->normalizeUsername($raw) : '';
    }

    private function signIn(string $username, UserInfo $userInfo): ?User
    {
        $ownTeams = $this->ownTeams($username === '' ? null : $this->userRepository->findByUsername($username));

        return $ownTeams === []
            ? $this->defaultUserProvider->get($userInfo)
            : $this->signInKeepingTeams($userInfo, $ownTeams);
    }

    /**
     * @return string[] ids of the account's teams that no role group grants
     */
    private function ownTeams(?User $user): array
    {
        if ($user === null) {
            return [];
        }

        $user->loadLinkMultipleField('teams');

        return array_values(array_diff($user->getLinkMultipleIdList('teams'), $this->configList('oidcTeamsIds')));
    }

    /**
     * @param string[] $teams ids of the teams EspoCRM's own sign-in synchronisation takes away
     */
    private function signInKeepingTeams(UserInfo $userInfo, array $teams): ?User
    {
        $user = $this->entityManager->getTransactionManager()->run(function () use ($userInfo, $teams): ?User {
            $user = $this->defaultUserProvider->get($userInfo);

            if ($user !== null) {
                $user->loadLinkMultipleField('teams');
                $user->set('teamsIds', array_values(array_unique([...$user->getLinkMultipleIdList('teams'), ...$teams])));
                $this->userRepository->save($user);
            }

            return $user;
        });

        if ($user !== null) {
            $this->aclCacheClearer->clearForUser($user);
        }

        return $user;
    }

    private function demote(?User $user): void
    {
        if ($user !== null) {
            $this->assignType($user, User::TYPE_REGULAR);
        }
    }

    private function assignType(User $user, string $type): void
    {
        if (!$user->isAdmin() && !$user->isRegular()) {
            return;
        }

        if ($user->get('type') === $type) {
            return;
        }

        $user->set('type', $type);
        $this->userRepository->save($user);
        $this->aclCacheClearer->clearForUser($user);
    }

    /**
     * @return string[]
     */
    private function configList(string $key): array
    {
        return $this->strings($this->config->get($key));
    }

    /**
     * @return string[]
     */
    private function strings(mixed $value): array
    {
        if (is_string($value)) {
            return $value === '' ? [] : [$value];
        }

        if (!is_array($value)) {
            return [];
        }

        return array_values(array_filter($value, static fn ($item): bool => is_string($item) && $item !== ''));
    }
}
