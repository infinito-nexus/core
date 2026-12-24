<?php

declare(strict_types=1);

use Drupal\Core\Site\Settings;
use Drupal\infinito_sso\Policy;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;

final class PolicyTest extends TestCase
{
    private const SETTINGS = [
        'administrator' => 'root',
        'administratorGroup' => '/administrators',
        'groupRoles' => ['/administrators' => 'administrator', '/writers' => 'content_editor'],
        'groupsClaim' => 'member_of',
        'localForm' => false,
        'loginLabel' => 'Sign in',
        'logoutUrl' => 'https://sso.example.invalid/logout',
        'usernameClaim' => 'login',
    ];

    public static function setUpBeforeClass(): void
    {
        require_once dirname(__DIR__, 3) . '/drupal_stubs.php';
        require_once dirname(__DIR__, 7) . '/files/drupal/infinito_sso/src/Policy.php';
    }

    public function testASiteWithoutThePlatformSignInHasNoPolicy(): void
    {
        Settings::$values = [];

        self::assertNull(Policy::active());
    }

    public function testAPolicyWithAMissingValueStopsTheSignIn(): void
    {
        Settings::$values = ['infinito_sso' => array_diff_key(self::SETTINGS, ['administratorGroup' => ''])];

        $this->expectException(ArgumentCountError::class);
        Policy::active();
    }

    public static function claims(): iterable
    {
        yield 'name and group' => [['login' => 'root', 'member_of' => ['/writers', '/administrators']], true];
        yield 'the name in other letters' => [['login' => 'Root', 'member_of' => ['/administrators']], false];
        yield 'a group that only starts alike' => [['login' => 'root', 'member_of' => ['/administrators/old']], false];
        yield 'the group as plain text' => [['login' => 'root', 'member_of' => '/administrators'], false];
        yield 'claims under other names' => [['sub' => 'root', 'groups' => ['/administrators']], false];
        yield 'no claims' => [[], false];
    }

    #[DataProvider('claims')]
    public function testOnlyNameAndGroupTogetherMakeTheAdministrator(array $claims, bool $expected): void
    {
        Settings::$values = ['infinito_sso' => self::SETTINGS];

        self::assertSame($expected, Policy::active()->isAdministrator($claims));
    }

    public function testEveryManagedRoleGetsAnAnswer(): void
    {
        Settings::$values = ['infinito_sso' => self::SETTINGS];

        self::assertSame(
            ['administrator' => false, 'content_editor' => true],
            Policy::active()->roles(['member_of' => ['/writers', '/strangers', 7, ['/administrators']]]),
        );
    }
}
