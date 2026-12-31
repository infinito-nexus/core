<?php

declare(strict_types=1);

namespace Infinito\Tests\Roles\WebAppEspocrm;

use Infinito\Tests\Espocrm\EntityManager;
use Infinito\Tests\Espocrm\PasswordHash;
use PHPUnit\Framework\TestCase;
use RuntimeException;

use function Infinito\Espocrm\Administrator\converge;

require_once dirname(__DIR__, 6) . '/roles/web-app-espocrm/files/php/carry_admin_username.php';
require_once __DIR__ . '/espo_user_stubs.php';

final class CarryAdminUsernameTest extends TestCase
{
    private const ENV = [
        'ESPOCRM_ADMIN_USERNAME' => 'platformadmin',
        'ESPOCRM_FORMER_ADMIN_USERNAME' => 'administrator',
    ];

    private const FORMER = ['id' => 'a1', 'userName' => 'Administrator', 'type' => 'admin', 'isActive' => true, 'password' => 'hashed:old'];
    private const PROMOTED = ['id' => 'c3', 'userName' => 'carol', 'type' => 'admin', 'isActive' => true, 'password' => 'hashed:carol'];
    private const COLLEAGUE = ['id' => 'd4', 'userName' => 'dave', 'type' => 'regular', 'isActive' => true, 'password' => 'hashed:dave'];

    private function update(EntityManager $espo, array $env = self::ENV): string
    {
        try {
            return converge($espo, new PasswordHash(), 'admin', $env);
        } catch (RuntimeException $error) {
            return $error->getMessage();
        }
    }

    public function testTheDeclaredAdministratorIsCreatedBesideSeveralOthers(): void
    {
        $espo = new EntityManager([self::PROMOTED, self::FORMER, self::COLLEAGUE]);

        $this->assertStringStartsWith('[CHANGED]', $this->update($espo));

        $this->assertSame('platformadmin', $espo->rows['new']['userName']);
        $this->assertSame('admin', $espo->rows['new']['type']);
        $this->assertSame([self::PROMOTED, self::COLLEAGUE], [$espo->rows['c3'], $espo->rows['d4']]);
    }

    public function testTheFormerAccountStaysWithAPasswordNobodyKnows(): void
    {
        $espo = new EntityManager([self::FORMER, self::PROMOTED]);
        $other = new EntityManager([self::FORMER, self::PROMOTED]);

        $this->update($espo);
        $this->update($other);

        $closed = $espo->rows['a1']['password'];
        $this->assertNotSame(self::FORMER['password'], $closed);
        $this->assertNotSame($other->rows['a1']['password'], $closed);
        $this->assertSame(array_replace(self::FORMER, ['password' => $closed]), $espo->rows['a1']);
    }

    public function testADemotedFormerAdministratorIsClosedToo(): void
    {
        $second = array_replace(self::COLLEAGUE, ['type' => 'admin']);
        $espo = new EntityManager([array_replace(self::FORMER, ['type' => 'regular']), self::PROMOTED, $second]);

        $this->assertStringStartsWith('[CHANGED]', $this->update($espo));

        $this->assertNotSame(self::FORMER['password'], $espo->rows['a1']['password']);
    }

    public function testTheDeclaredAdministratorIsCreatedWhereNoFormerOneIsLeft(): void
    {
        $espo = new EntityManager([self::COLLEAGUE]);

        $this->assertStringStartsWith('[CHANGED]', $this->update($espo));

        $this->assertSame('admin', $espo->rows['new']['type']);
        $this->assertSame(self::COLLEAGUE, $espo->rows['d4']);
    }

    public function testTheReportSaysWhetherAFormerAccountWasClosed(): void
    {
        $closed = $this->update(new EntityManager([self::FORMER, self::PROMOTED]));
        $missing = $this->update(new EntityManager([self::PROMOTED]));

        $this->assertStringContainsString("'administrator' got a random password", $closed);
        $this->assertStringContainsString("no account is called 'administrator'", $missing);
    }

    public function testTheOnlyAdministratorIsCarriedAsBefore(): void
    {
        $espo = new EntityManager([self::FORMER, self::COLLEAGUE]);

        $this->assertStringStartsWith('[CHANGED]', $this->update($espo));

        $this->assertSame(
            ['a1' => array_replace(self::FORMER, ['userName' => 'platformadmin']), 'd4' => self::COLLEAGUE],
            $espo->rows
        );
    }

    public function testAPersonWhoIsTheOnlyAdministratorKeepsTheirAccount(): void
    {
        $espo = new EntityManager([self::PROMOTED, array_replace(self::FORMER, ['type' => 'regular'])]);

        $this->assertStringStartsWith('[CHANGED]', $this->update($espo));

        $this->assertSame(self::PROMOTED, $espo->rows['c3']);
        $this->assertSame('platformadmin', $espo->rows['new']['userName']);
        $this->assertNotSame(self::FORMER['password'], $espo->rows['a1']['password']);
    }

    public function testAnOnlyAdministratorThatIsSwitchedOffGetsANewOneBesideIt(): void
    {
        $former = array_replace(self::FORMER, ['isActive' => false]);
        $espo = new EntityManager([$former]);

        $this->assertStringStartsWith('[CHANGED]', $this->update($espo));

        $this->assertTrue($espo->rows['new']['isActive']);
        $this->assertSame(array_replace($former, ['password' => $espo->rows['a1']['password']]), $espo->rows['a1']);
    }

    public function testASecondDeployChangesNothing(): void
    {
        $espo = new EntityManager([self::FORMER, self::PROMOTED]);
        $this->update($espo);
        $after = $espo->rows;

        $this->assertStringStartsWith('[UNCHANGED]', $this->update($espo));

        $this->assertSame($after, $espo->rows);
    }

    public function testNothingHappensWhereTheDeclaredAdministratorExists(): void
    {
        $declared = array_replace(self::PROMOTED, ['userName' => 'platformadmin']);
        $espo = new EntityManager([self::FORMER, $declared]);

        $this->assertStringStartsWith('[UNCHANGED]', $this->update($espo, ['ESPOCRM_ADMIN_USERNAME' => 'platformadmin']));

        $this->assertSame(['a1' => self::FORMER, 'c3' => $declared], $espo->rows);
    }

    public function testTheDeclaredAccountASignInCreatedGetsTheAdministratorRight(): void
    {
        $declared = array_replace(self::COLLEAGUE, ['userName' => 'platformadmin']);
        $espo = new EntityManager([self::FORMER, self::PROMOTED, $declared]);

        $this->assertStringStartsWith('[CHANGED]', $this->update($espo));

        $this->assertSame(array_replace($declared, ['type' => 'admin']), $espo->rows['d4']);
        $this->assertSame(self::PROMOTED, $espo->rows['c3']);
        $this->assertNotSame(self::FORMER['password'], $espo->rows['a1']['password']);
        $this->assertStringStartsWith('[UNCHANGED]', $this->update($espo));
    }

    public function testTheOnlyAdministratorKeepsItsNameWhereTheDeclaredAccountExists(): void
    {
        $declared = array_replace(self::COLLEAGUE, ['userName' => 'platformadmin']);
        $espo = new EntityManager([self::FORMER, $declared]);

        $this->assertStringStartsWith('[CHANGED]', $this->update($espo));

        $this->assertSame(['Administrator', 'platformadmin'], array_column($espo->rows, 'userName'));
        $this->assertSame('admin', $espo->rows['d4']['type']);
    }

    public function testADeclaredAccountThatIsSwitchedOffClosesNoOtherAccount(): void
    {
        $declared = array_replace(self::COLLEAGUE, ['userName' => 'platformadmin', 'isActive' => false]);
        $espo = new EntityManager([self::FORMER, $declared]);

        $refusal = $this->update($espo);

        $this->assertStringContainsString("did not make 'platformadmin' an administrator", $refusal);
        $this->assertStringContainsString('activate or rename', $refusal);
        $this->assertSame(['a1' => self::FORMER, 'd4' => $declared], $espo->rows);
    }

    public function testASuperAdministratorWithTheDeclaredNameStaysOne(): void
    {
        $declared = array_replace(self::COLLEAGUE, ['userName' => 'platformadmin', 'type' => 'super-admin']);
        $espo = new EntityManager([self::FORMER, $declared]);

        $this->assertStringStartsWith('[UNCHANGED]', $this->update($espo));

        $this->assertSame(['a1' => self::FORMER, 'd4' => $declared], $espo->rows);
    }

    public function testNoHalfAccountIsLeftWhereTheRightIsNotGiven(): void
    {
        $espo = new EntityManager([self::FORMER, self::PROMOTED], demotes: 'platformadmin');

        $this->assertStringContainsString("did not make 'platformadmin' an administrator", $this->update($espo));

        $this->assertSame(['a1' => self::FORMER, 'c3' => self::PROMOTED], $espo->rows);
    }

    public function testNoAccountIsLeftWhereTheFormerPasswordCannotBeClosed(): void
    {
        $espo = new EntityManager([self::FORMER, self::PROMOTED], refuses: 'Administrator');

        $this->assertSame('the database refuses the row', $this->update($espo));

        $this->assertSame(['a1' => self::FORMER, 'c3' => self::PROMOTED], $espo->rows);
    }

    public function testAnEmptyFormerNameFailsBeforeAnyAccountIsTouched(): void
    {
        $espo = new EntityManager([self::FORMER, self::PROMOTED]);

        $this->assertSame(
            'ESPOCRM_FORMER_ADMIN_USERNAME is empty',
            $this->update($espo, ['ESPOCRM_FORMER_ADMIN_USERNAME' => ''] + self::ENV)
        );

        $this->assertSame(['a1' => self::FORMER, 'c3' => self::PROMOTED], $espo->rows);
    }
}
