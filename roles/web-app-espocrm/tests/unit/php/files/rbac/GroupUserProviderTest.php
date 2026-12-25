<?php

declare(strict_types=1);

namespace Espo\Core\Authentication\Oidc\UserProvider {
    use Espo\Entities\User;

    class UserInfo
    {
        public function __construct(private array $claims)
        {
        }

        public function get(string $name): mixed
        {
            return $this->claims[$name] ?? null;
        }
    }

    class DefaultUserProvider
    {
        public int $calls = 0;

        /**
         * @param list<string>|null $mappedTeams ids of the teams the sign-in leaves the account as its
         *        only ones, null when it does not synchronise teams
         */
        public function __construct(public ?User $user, private ?array $mappedTeams)
        {
        }

        public function get(UserInfo $userInfo): ?User
        {
            ++$this->calls;

            if ($this->mappedTeams !== null) {
                $this->user?->inTeams($this->mappedTeams);
            }

            return $this->user;
        }
    }

    class UserRepository
    {
        public array $saved = [];
        public bool $unreachable = false;

        public function __construct(public array $users)
        {
        }

        public function findByUsername(string $username): ?User
        {
            return $this->users[$username] ?? null;
        }

        public function save(User $user): void
        {
            if ($this->unreachable) {
                throw new \RuntimeException('the database is gone');
            }

            $this->saved[] = $user->userName;

            if ($user->get('teamsIds') !== null) {
                $user->inTeams($user->get('teamsIds'));
            }
        }
    }

    class Sync
    {
        public function normalizeUsername(string $username): string
        {
            return strtolower($username);
        }
    }
}

namespace Espo\Core\Authentication\Oidc {
    use Espo\Core\Authentication\Oidc\UserProvider\UserInfo;
    use Espo\Entities\User;

    interface UserProvider
    {
        public function get(UserInfo $userInfo): ?User;
    }
}

namespace {

    use Espo\Core\Acl\Cache\Clearer;
    use Espo\Core\Authentication\Oidc\UserProvider\DefaultUserProvider;
    use Espo\Core\Authentication\Oidc\UserProvider\Sync;
    use Espo\Core\Authentication\Oidc\UserProvider\UserInfo;
    use Espo\Core\Authentication\Oidc\UserProvider\UserRepository;
    use Espo\Core\Utils\Config;
    use Espo\Core\Utils\Log;
    use Espo\Entities\User;
    use Espo\Modules\InfinitoRbac\Classes\Oidc\GroupUserProvider;
    use Espo\ORM\EntityManager;
    use Espo\ORM\TransactionManager;
    use PHPUnit\Framework\TestCase;

    require_once __DIR__ . '/espo_stubs.php';
    require_once dirname(__DIR__, 7) . '/roles/web-app-espocrm/files/php/rbac/group_user_provider.php';

    final class GroupUserProviderTest extends TestCase
    {
        private const ADMIN_GROUP = '/roles/web-app-espocrm/administrator';
        private const USER_GROUP = '/roles/web-app-espocrm/user';

        private DefaultUserProvider $defaultUserProvider;
        private UserRepository $userRepository;
        private Clearer $clearer;

        private function provider(
            ?User $created,
            array $existing = [],
            ?array $config = null,
            ?array $mappedTeams = null,
        ): GroupUserProvider {
            $this->defaultUserProvider = new DefaultUserProvider($created, $mappedTeams);
            $this->userRepository = new UserRepository($existing);
            $this->clearer = new Clearer();

            return new GroupUserProvider(
                $this->defaultUserProvider,
                $this->userRepository,
                new EntityManager(new TransactionManager($existing)),
                new Sync(),
                new Config($config ?? [
                    'oidcGroupClaim' => 'groups',
                    'oidcUsernameClaim' => 'preferred_username',
                    'infinitoOidcAllowedGroups' => [self::ADMIN_GROUP, self::USER_GROUP],
                    'infinitoOidcAdministratorGroups' => [self::ADMIN_GROUP],
                    'infinitoOidcProtectedUsers' => ['platformadmin'],
                    'oidcTeamsIds' => ['team-users', 'team-managers'],
                ]),
                $this->clearer,
                new Log(),
            );
        }

        private static function claims(string $username, array $groups): UserInfo
        {
            return new UserInfo(['preferred_username' => $username, 'groups' => $groups]);
        }

        /**
         * Sign an existing account in as a member of the user group.
         *
         * @param list<string> $storedTeams ids of the teams the account belongs to before the sign-in
         * @return list<string> ids of the teams it belongs to afterwards, sorted
         */
        private function teamsAfterSignIn(array $storedTeams): array
        {
            $alice = (new User('alice', User::TYPE_REGULAR))->inTeams($storedTeams);

            $user = $this->provider($alice, ['alice' => $alice], null, ['team-users'])
                ->get(self::claims('Alice', [self::USER_GROUP]));
            $user->loadLinkMultipleField('teams');
            $teams = $user->getLinkMultipleIdList('teams');
            sort($teams);

            return $teams;
        }

        public function testATeamNoRoleGroupGrantsStaysAtSignIn(): void
        {
            self::assertSame(['sales', 'support', 'team-users'], $this->teamsAfterSignIn(['sales', 'support']));
            self::assertSame(['alice'], $this->userRepository->saved);
            self::assertSame(['alice'], $this->clearer->cleared);
        }

        public function testTheTeamOfALeftRoleGroupIsNotGivenBack(): void
        {
            self::assertSame(['sales', 'team-users'], $this->teamsAfterSignIn(['team-managers', 'sales']));
        }

        public function testASignInThatBreaksHalfwayLeavesTheTeamsAsTheyWere(): void
        {
            $alice = (new User('alice', User::TYPE_REGULAR))->inTeams(['sales', 'support']);
            $provider = $this->provider($alice, ['alice' => $alice], null, ['team-users']);
            $this->userRepository->unreachable = true;

            $broken = null;
            try {
                $provider->get(self::claims('Alice', [self::USER_GROUP]));
            } catch (\RuntimeException $error) {
                $broken = $error->getMessage();
            }

            $alice->loadLinkMultipleField('teams');
            self::assertSame('the database is gone', $broken);
            self::assertSame(['sales', 'support'], $alice->getLinkMultipleIdList('teams'));
        }

        public function testAnAccountWithoutATeamOfItsOwnIsNotSavedAgain(): void
        {
            self::assertSame(['team-users'], $this->teamsAfterSignIn(['team-managers']));
            self::assertSame([], $this->userRepository->saved);
        }

        public function testAMemberOfTheUserGroupSignsInAsARegularUser(): void
        {
            $biber = new User('biber', User::TYPE_REGULAR);

            $user = $this->provider($biber)->get(self::claims('biber', [self::USER_GROUP]));

            self::assertSame($biber, $user);
            self::assertSame(User::TYPE_REGULAR, $user->get('type'));
            self::assertSame([], $this->userRepository->saved);
        }

        public function testAUserOutsideEveryRoleGroupIsRefusedBeforeAnAccountIsCreated(): void
        {
            $user = $this->provider(new User('biber', User::TYPE_REGULAR))->get(self::claims('biber', ['/roles/web-app-other/user']));

            self::assertNull($user);
            self::assertSame(0, $this->defaultUserProvider->calls);
        }

        public function testARefusedAdministratorAccountIsDemoted(): void
        {
            $former = new User('former', User::TYPE_ADMIN);

            $user = $this->provider(null, ['former' => $former])->get(self::claims('Former', []));

            self::assertNull($user);
            self::assertSame(User::TYPE_REGULAR, $former->get('type'));
            self::assertSame(['former'], $this->userRepository->saved);
            self::assertSame(['former'], $this->clearer->cleared);
        }

        public function testTheAdministratorGroupPromotesAtSignIn(): void
        {
            $biber = new User('biber', User::TYPE_REGULAR);

            $user = $this->provider($biber)->get(self::claims('biber', [self::ADMIN_GROUP]));

            self::assertSame(User::TYPE_ADMIN, $user->get('type'));
            self::assertSame(['biber'], $this->userRepository->saved);
            self::assertSame(['biber'], $this->clearer->cleared);
        }

        public function testLeavingTheAdministratorGroupDemotesAtSignIn(): void
        {
            $biber = new User('biber', User::TYPE_ADMIN);

            $user = $this->provider($biber)->get(self::claims('biber', [self::USER_GROUP]));

            self::assertSame(User::TYPE_REGULAR, $user->get('type'));
            self::assertSame(['biber'], $this->userRepository->saved);
        }

        public function testTheProtectedAdministratorSignsInWithoutAGroupAndKeepsItsType(): void
        {
            $admin = new User('platformadmin', User::TYPE_ADMIN);

            $user = $this->provider($admin)->get(self::claims('platformadmin', []));

            self::assertSame($admin, $user);
            self::assertSame(User::TYPE_ADMIN, $user->get('type'));
            self::assertSame([], $this->userRepository->saved);
        }

        public function testAPortalUserKeepsItsType(): void
        {
            $portal = new User('customer', User::TYPE_PORTAL);

            $user = $this->provider($portal)->get(self::claims('customer', [self::ADMIN_GROUP]));

            self::assertSame(User::TYPE_PORTAL, $user->get('type'));
            self::assertSame([], $this->userRepository->saved);
        }

        public function testAMissingGroupListRefusesEveryUnprotectedUser(): void
        {
            $user = $this->provider(new User('biber', User::TYPE_REGULAR), [], [
                'oidcGroupClaim' => 'groups',
                'oidcUsernameClaim' => 'preferred_username',
            ])->get(self::claims('biber', [self::USER_GROUP]));

            self::assertNull($user);
            self::assertSame(0, $this->defaultUserProvider->calls);
        }
    }
}
