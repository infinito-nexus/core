<?php

declare(strict_types=1);

use Infinito\Tests\Magento\Database;
use Infinito\Tests\Magento\UserFactory;
use PHPUnit\Framework\TestCase;

use function Infinito\Magento\Administrator\createMissing;

require_once dirname(__DIR__, 6) . '/roles/web-app-magento/files/php/create_missing_administrator.php';
require_once __DIR__ . '/magento_stubs.php';

final class CreateMissingAdministratorTest extends TestCase
{
    private const ENV = [
        'MAGENTO_FORMER_ADMIN_USERNAME' => 'administrator',
        'MAGENTO_ADMIN_USERNAME' => 'platformadmin',
        'MAGENTO_ADMIN_PASSWORD' => 'declared-pass-1',
        'MAGENTO_ADMIN_EMAIL' => 'platformadmin@example.org',
        'MAGENTO_ADMIN_FIRSTNAME' => 'Platform',
        'MAGENTO_ADMIN_LASTNAME' => 'Administrator',
    ];

    private const FORMER = [
        'user_id' => 1,
        'username' => 'administrator',
        'password' => 'hashed:former-pass-1',
        'email' => 'administrator@example.org',
        'firstname' => 'Administrator',
        'lastname' => 'Example',
        'is_active' => 1,
        'lognum' => 42,
    ];

    private const COLLEAGUE = [
        'user_id' => 2,
        'username' => 'carol',
        'password' => 'hashed:carol-pass-1',
        'email' => 'carol@example.org',
        'firstname' => 'Carol',
        'lastname' => 'Example',
        'is_active' => 1,
        'lognum' => 7,
    ];

    private function refusal(Database $database, array $env = self::ENV): string
    {
        try {
            createMissing(new UserFactory($database), $env);
        } catch (Exception $error) {
            return $error->getMessage();
        }

        return '';
    }

    private function assertUntouched(Database $database): void
    {
        $this->assertSame([[1 => self::FORMER], [1 => 1]], [$database->accounts, $database->grants]);
    }

    public function testTheDeclaredAdministratorIsCreatedWithTheRoleOfTheFormerOne(): void
    {
        $database = new Database([self::FORMER, self::COLLEAGUE], [1 => 5, 2 => 1], [1, 5]);

        $this->assertTrue(createMissing(new UserFactory($database), self::ENV));

        $created = $database->byUsername()['platformadmin'];
        $this->assertSame('hashed:declared-pass-1', $created['password']);
        $this->assertSame('platformadmin@example.org', $created['email']);
        $this->assertSame(1, $created['is_active']);
        $this->assertSame(5, $database->grants[$created['user_id']]);
    }

    public function testTheFormerPasswordIsClosedAndEveryoneKeepsTheirAccount(): void
    {
        $database = new Database([self::FORMER, self::COLLEAGUE], [1 => 1, 2 => 1]);

        createMissing(new UserFactory($database), self::ENV);

        $former = $database->accounts[1];
        $this->assertNotSame(self::FORMER['password'], $former['password']);
        $this->assertNotSame('hashed:declared-pass-1', $former['password']);
        $this->assertSame(['password' => $former['password']] + self::FORMER, ['password' => $former['password']] + $former);
        $this->assertSame(self::COLLEAGUE, $database->accounts[2]);
        $this->assertSame(1, $database->grants[1]);
    }

    public function testTwoInstallationsNeverShareTheClosingPassword(): void
    {
        $first = new Database([self::FORMER], [1 => 1]);
        $second = new Database([self::FORMER], [1 => 1]);

        createMissing(new UserFactory($first), self::ENV);
        createMissing(new UserFactory($second), self::ENV);

        $this->assertNotSame($first->accounts[1]['password'], $second->accounts[1]['password']);
    }

    public function testASecondDeployChangesNothing(): void
    {
        $database = new Database([self::FORMER, self::COLLEAGUE], [1 => 1, 2 => 1]);
        createMissing(new UserFactory($database), self::ENV);
        $after = [$database->accounts, $database->grants];

        $this->assertFalse(createMissing(new UserFactory($database), self::ENV));

        $this->assertSame($after, [$database->accounts, $database->grants]);
    }

    public function testNothingHappensWhereTheDeclaredAdministratorExists(): void
    {
        $declared = ['user_id' => 3, 'username' => 'platformadmin', 'email' => 'platformadmin@example.org'] + self::FORMER;
        $database = new Database([self::FORMER, $declared], [1 => 1, 3 => 1]);

        $this->assertFalse(createMissing(new UserFactory($database), ['MAGENTO_ADMIN_USERNAME' => 'platformadmin']));

        $this->assertSame([1 => self::FORMER, 3 => $declared], $database->accounts);
    }

    public function testNoHalfAccountIsLeftWhereMagentoGrantsNoRole(): void
    {
        $database = new Database([self::FORMER], [1 => 1], []);

        $this->assertStringContainsString('did not grant the administrator role', $this->refusal($database));

        $this->assertUntouched($database);
    }

    public function testNoAccountIsLeftWhereAnotherOneHoldsTheDeclaredEmailAddress(): void
    {
        $colleague = ['email' => 'platformadmin@example.org'] + self::COLLEAGUE;
        $database = new Database([self::FORMER, $colleague], [1 => 1, 2 => 1]);

        $this->assertSame('another account holds this email address', $this->refusal($database));

        $this->assertSame([1 => self::FORMER, 2 => $colleague], $database->accounts);
    }

    public function testNoAccountIsLeftWhereTheFormerPasswordCannotBeClosed(): void
    {
        $database = new Database([self::FORMER], [1 => 1], [1], ['administrator']);

        $this->assertSame('the database refuses the row', $this->refusal($database));

        $this->assertUntouched($database);
    }

    public function testAFormerAdministratorWithoutARoleHandsNothingOver(): void
    {
        $database = new Database([self::FORMER], []);

        $this->assertStringContainsString('holds no role to hand over', $this->refusal($database));

        $this->assertSame([1 => self::FORMER], $database->accounts);
    }

    public function testAnInstallationWithNeitherAdministratorFails(): void
    {
        $database = new Database([self::COLLEAGUE], [2 => 1]);

        $this->assertStringContainsString("neither the declared administrator 'platformadmin'", $this->refusal($database));

        $this->assertSame([2 => self::COLLEAGUE], $database->accounts);
    }

    public function testTheSettingTheRefusalNamesLetsTheNextDeployTakeOver(): void
    {
        $database = new Database([self::COLLEAGUE], [2 => 1]);

        $refusal = $this->refusal($database);

        $this->assertStringContainsString('services.magento.former_administrator', $refusal);
        $this->assertStringContainsString('random password', $refusal);
        $this->assertTrue(
            createMissing(new UserFactory($database), ['MAGENTO_FORMER_ADMIN_USERNAME' => 'carol'] + self::ENV)
        );
        $this->assertSame([2 => 1, 3 => 1], $database->grants);
    }

    public function testAnEmptyVariableFailsBeforeAnyAccountIsTouched(): void
    {
        $database = new Database([self::FORMER], [1 => 1]);

        $this->assertSame(
            'MAGENTO_ADMIN_EMAIL is empty',
            $this->refusal($database, ['MAGENTO_ADMIN_EMAIL' => ''] + self::ENV)
        );

        $this->assertUntouched($database);
    }
}
