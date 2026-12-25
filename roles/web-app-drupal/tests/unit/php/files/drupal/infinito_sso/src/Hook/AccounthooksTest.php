<?php

declare(strict_types=1);

use Drupal\Core\Entity\EntityTypeManagerInterface;
use Drupal\Core\Form\FormStateInterface;
use Drupal\Core\Site\Settings;
use Drupal\infinito_sso\Hook\AccountHooks;
use Drupal\openid_connect\OpenIDConnectAuthmap;
use Drupal\user\LogoutFinalizer;
use Drupal\user\UserInterface;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\Attributes\RunTestsInSeparateProcesses;
use PHPUnit\Framework\TestCase;
use Symfony\Component\HttpFoundation\RequestStack;
use Symfony\Component\HttpKernel\Exception\AccessDeniedHttpException;

require_once dirname(__DIR__, 4) . '/drupal_stubs.php';

final class StandInAccount implements UserInterface
{
    /**
     * @param list<string> $roles
     * @param list<string> $stored
     */
    public function __construct(
        private int $id,
        private string $name,
        public array $roles,
        private bool $unsaved = false,
        private array $stored = [],
    ) {
    }

    public function getOriginal(): self
    {
        return new self($this->id, $this->name, $this->stored);
    }

    public function id(): string
    {
        return (string) $this->id;
    }

    public function hasRole(string $role): bool
    {
        return in_array($role, $this->roles, true);
    }

    public function getAccountName(): string
    {
        return $this->name;
    }

    public function isNew(): bool
    {
        return $this->unsaved;
    }

    public function addRole(string $role): void
    {
        $this->roles = array_values(array_unique([...$this->roles, $role]));
    }

    public function removeRole(string $role): void
    {
        $this->roles = array_values(array_diff($this->roles, [$role]));
    }
}

#[RunTestsInSeparateProcesses]
final class AccounthooksTest extends TestCase
{
    private const ADMINISTRATORS = '/roles/cms/administrator';
    private const EDITORS = '/roles/cms/editor';
    private const POLICY = [
        'administrator' => 'root',
        'administratorGroup' => self::ADMINISTRATORS,
        'groupRoles' => [self::ADMINISTRATORS => 'administrator', self::EDITORS => 'content_editor'],
        'groupsClaim' => 'groups',
        'localForm' => false,
        'loginLabel' => 'Sign in',
        'logoutUrl' => 'https://sso.example.invalid/logout',
        'usernameClaim' => 'preferred_username',
    ];

    private OpenIDConnectAuthmap $authmap;
    private StandInAccount $administrator;
    private AccountHooks $hooks;
    private LogoutFinalizer $logout;
    private RequestStack $requests;

    protected function setUp(): void
    {
        require_once dirname(__DIR__, 4) . '/symfony_stubs.php';
        $source = dirname(__DIR__, 8) . '/files/drupal/infinito_sso/src';
        require_once "{$source}/Policy.php";
        require_once "{$source}/Hook/AccountHooks.php";
        Settings::$values = ['infinito_sso' => self::POLICY];
        $this->authmap = new OpenIDConnectAuthmap();
        $this->administrator = new StandInAccount(1, 'renamed', []);
        $accounts = new class ($this->administrator) implements EntityTypeManagerInterface {
            public function __construct(private StandInAccount $administrator)
            {
            }

            public function getStorage(string $type): object
            {
                return $this;
            }

            public function load(int $id): ?StandInAccount
            {
                return $id === 1 ? $this->administrator : null;
            }
        };
        $this->logout = new LogoutFinalizer();
        $this->requests = new RequestStack();
        $this->requests->set('uid', 7);
        $this->hooks = new AccountHooks($this->authmap, $accounts, $this->logout, $this->requests);
    }

    /**
     * @param array<string, mixed> $claims
     * @return array<string, mixed>
     */
    private static function signIn(array $claims): array
    {
        return ['plugin_id' => 'generic', 'sub' => 'subject', 'userinfo' => $claims];
    }

    public function testTheOwnerOfTheAdministratorGetsTheLocalAccount(): void
    {
        $context = self::signIn(['preferred_username' => 'root', 'groups' => [self::ADMINISTRATORS]]);

        self::assertSame($this->administrator, $this->hooks->guardAdministrator(false, $context));
        self::assertSame(['generic' => 'subject'], $this->authmap->getConnectedAccounts($this->administrator));
        self::assertTrue($this->hooks->guardAdministrator($this->administrator, $context));
    }

    public static function strangers(): iterable
    {
        yield 'the name without the group' => [['preferred_username' => 'root', 'groups' => [self::EDITORS]]];
        yield 'the name without any group claim' => [['preferred_username' => 'root']];
        yield 'the group under another name' => [['preferred_username' => 'eve', 'groups' => [self::ADMINISTRATORS]]];
    }

    #[DataProvider('strangers')]
    public function testNobodyElseGetsTheLocalAdministrator(array $claims): void
    {
        $context = self::signIn($claims);

        self::assertTrue($this->hooks->guardAdministrator(false, $context));
        self::assertSame([], $this->authmap->links);
        self::assertFalse($this->hooks->guardAdministrator($this->administrator, $context));
        self::assertTrue($this->hooks->guardAdministrator(new StandInAccount(7, 'root', []), $context));
    }

    public function testNobodySignsInWithoutAPolicy(): void
    {
        Settings::$values = [];

        self::assertFalse($this->hooks->guardAdministrator(false, self::signIn(['preferred_username' => 'eve'])));
    }

    public static function groupClaims(): iterable
    {
        yield 'an editor' => [[self::EDITORS], ['kept', 'content_editor']];
        yield 'an administrator' => [[self::ADMINISTRATORS], ['kept', 'administrator']];
        yield 'both groups' => [[self::EDITORS, self::ADMINISTRATORS], ['kept', 'administrator', 'content_editor']];
        yield 'a group of another application' => [['/roles/other/administrator'], ['kept']];
        yield 'no group' => [[], ['kept']];
        yield 'a claim that is no list' => [self::ADMINISTRATORS, ['kept']];
    }

    #[DataProvider('groupClaims')]
    public function testTheRolesFollowTheGroupsOfThisSignIn(mixed $groups, array $expected): void
    {
        foreach (['biber', 'root'] as $name) {
            foreach ([['kept'], ['kept', 'administrator', 'content_editor']] as $before) {
                $account = new StandInAccount(7, $name, $before);
                $this->hooks->assignRoles($account, self::signIn(['preferred_username' => $name, 'groups' => $groups]));
                self::assertEqualsCanonicalizing($expected, $account->roles);
            }
        }
    }

    public function testTheLocalAdministratorKeepsItsRoles(): void
    {
        $this->administrator->roles = ['administrator'];
        $this->hooks->assignRoles($this->administrator, self::signIn(['preferred_username' => 'root', 'groups' => []]));

        self::assertSame(['administrator'], $this->administrator->roles);
    }

    public static function saves(): iterable
    {
        $asked = ['kept', 'administrator'];
        yield 'an account from the provider' => [
            new StandInAccount(7, 'biber', $asked, stored: ['content_editor']),
            ['kept', 'content_editor'],
        ];
        yield 'an account from the provider with the name of the administrator' => [
            new StandInAccount(7, 'root', $asked, stored: []),
            ['kept'],
        ];
        yield 'an account of Drupal' => [new StandInAccount(8, 'local', $asked), $asked];
        yield 'a new account' => [new StandInAccount(9, 'biber', $asked, unsaved: true), $asked];
        yield 'the local administrator' => [new StandInAccount(1, 'renamed', $asked), $asked];
    }

    #[DataProvider('saves')]
    public function testASaveOutsideTheSignInKeepsTheRolesOfTheGroups(StandInAccount $account, array $expected): void
    {
        $this->authmap->links = array_fill_keys(['biber', 'renamed', 'root'], ['generic' => 'subject']);
        $this->hooks->keepRoles($account);

        self::assertEqualsCanonicalizing($expected, $account->roles);
    }

    public function testTheSaveOfASignInStoresTheRolesOfTheGroups(): void
    {
        $this->authmap->links = ['biber' => ['generic' => 'subject']];
        $account = new StandInAccount(7, 'biber', ['content_editor'], stored: ['content_editor']);
        $this->hooks->assignRoles($account, self::signIn(['preferred_username' => 'biber', 'groups' => [self::ADMINISTRATORS]]));
        $this->hooks->keepRoles($account);

        self::assertSame(['administrator'], $account->roles);
    }

    public function testASignInBesideTheProviderEndsForALinkedAccount(): void
    {
        $this->authmap->links = ['biber' => ['generic' => 'subject']];
        $account = new StandInAccount(7, 'biber', ['administrator']);

        try {
            $this->hooks->refuseLocalLogin($account);
            self::fail('the sign-in went on');
        } catch (AccessDeniedHttpException) {
            self::assertTrue($this->logout->ended);
            self::assertNull($this->requests->get('uid'));
        }
    }

    public function testASignInThroughTheProviderGoesOn(): void
    {
        $this->authmap->links = ['biber' => ['generic' => 'subject']];
        $account = new StandInAccount(7, 'biber', []);
        $this->hooks->assignRoles($account, self::signIn(['preferred_username' => 'biber', 'groups' => [self::EDITORS]]));
        $this->hooks->refuseLocalLogin($account);

        self::assertFalse($this->logout->ended);
        self::assertSame(7, $this->requests->get('uid'));
    }

    public static function localAccounts(): iterable
    {
        yield 'an account of Drupal' => [new StandInAccount(8, 'local', ['administrator'])];
        yield 'the local administrator' => [new StandInAccount(1, 'renamed', ['administrator'])];
    }

    #[DataProvider('localAccounts')]
    public function testALocalAccountSignsInBesideTheProvider(StandInAccount $account): void
    {
        $this->authmap->links = ['renamed' => ['generic' => 'subject']];
        $this->hooks->refuseLocalLogin($account);

        self::assertFalse($this->logout->ended);
        self::assertSame(7, $this->requests->get('uid'));
    }

    public static function forms(): iterable
    {
        yield 'an account from the provider' => [new StandInAccount(7, 'biber', []), true];
        yield 'an account of Drupal' => [new StandInAccount(8, 'local', []), false];
        yield 'a new account' => [new StandInAccount(9, 'biber', [], unsaved: true), false];
        yield 'the local administrator' => [new StandInAccount(1, 'renamed', []), false];
    }

    #[DataProvider('forms')]
    public function testOnlyTheFieldsOfTheProviderAreLockedAndSayWhy(StandInAccount $account, bool $locked): void
    {
        $this->authmap->links = ['biber' => ['generic' => 'subject'], 'renamed' => ['generic' => 'other']];
        $state = new class ($account) implements FormStateInterface {
            public function __construct(private StandInAccount $account)
            {
            }

            public function getFormObject(): object
            {
                return $this;
            }

            public function getEntity(): StandInAccount
            {
                return $this->account;
            }
        };
        $form = ['account' => ['pass' => ['#description' => 'Change it here.'], 'roles' => []]];
        $this->hooks->lockAccount($form, $state);
        ['pass' => $password, 'roles' => $roles] = $form['account'];

        self::assertSame(
            $locked ? ['administrator' => true, 'content_editor' => true] : [],
            array_map(static fn (array $field): bool => $field['#disabled'], $roles),
        );
        self::assertSame($locked, $password['#description'] !== 'Change it here.');
        self::assertCount($locked ? 2 : 0, array_filter(array_column($roles, '#description')));
    }

    public static function resetTabs(): iterable
    {
        yield 'Keycloak alone' => [['infinito_sso' => self::POLICY], ['user.login']];
        yield 'the local form beside Keycloak' => [
            ['infinito_sso' => ['localForm' => true] + self::POLICY],
            ['user.login', 'user.pass'],
        ];
        yield 'no Keycloak' => [[], ['user.login', 'user.pass']];
    }

    #[DataProvider('resetTabs')]
    public function testThePasswordResetIsOfferedOnlyBesideTheLocalForm(array $settings, array $expected): void
    {
        Settings::$values = $settings;
        $data = ['tabs' => [['user.login' => [], 'user.pass' => []]]];
        $this->hooks->hideReset($data);

        self::assertSame($expected, array_keys($data['tabs'][0]));
    }
}
