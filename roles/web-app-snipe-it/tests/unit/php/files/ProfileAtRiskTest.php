<?php

declare(strict_types=1);

use App\Models\Setting;
use App\Models\User;
use PHPUnit\Framework\TestCase;

require_once __DIR__ . '/snipe_it/models.php';

final class ProfileAtRiskTest extends TestCase
{
    private const COLUMNS = [
        'ldap_phone_field' => 'phone',
        'ldap_jobtitle' => 'jobtitle',
        'ldap_display_name' => 'display_name',
    ];

    private const WANTED = [
        'ldap_phone_field' => 'telephonenumber',
        'ldap_jobtitle' => 'title',
        'ldap_display_name' => 'displayname',
    ];

    private const UNMAPPED = ['ldap_phone_field' => null, 'ldap_jobtitle' => '', 'ldap_display_name' => null];

    private string $root;

    private string $workingDirectory;

    protected function setUp(): void
    {
        $this->workingDirectory = (string) getcwd();
        $this->root = sys_get_temp_dir() . '/snipeitprofile' . bin2hex(random_bytes(6));
        mkdir($this->root . '/vendor', 0700, true);
        mkdir($this->root . '/bootstrap', 0700);
        touch($this->root . '/vendor/autoload.php');
        copy(__DIR__ . '/snipe_it/app.php', $this->root . '/bootstrap/app.php');
        chdir($this->root);
    }

    protected function tearDown(): void
    {
        chdir($this->workingDirectory);
        array_map(putenv(...), ['SNIPE_IT_SETTINGS', 'SNIPE_IT_PROFILE_COLUMNS', 'SNIPE_IT_PROFILE_PROTECTED']);
        unlink($this->root . '/vendor/autoload.php');
        unlink($this->root . '/bootstrap/app.php');
        rmdir($this->root . '/vendor');
        rmdir($this->root . '/bootstrap');
        rmdir($this->root);
    }

    /**
     * @param array<string, string|null> $values the filled columns of the account
     * @return array<string, string|null> the stored account
     */
    private static function user(string $username, array $values): array
    {
        return $values + [
            'username' => $username,
            'phone' => null,
            'jobtitle' => null,
            'display_name' => null,
            'notes' => null,
            'deleted_at' => null,
        ];
    }

    /**
     * @param array<string, string|null> $stored the settings row
     * @param list<array<string, string|null>> $users the stored accounts
     * @param array<string, string> $wanted the settings the deploy writes
     * @param string $columns the encoded column map
     * @return string what the script prints
     */
    private function report(array $stored, array $users, array $wanted, string $columns): string
    {
        Setting::$row = $stored;
        User::$rows = $users;
        putenv('SNIPE_IT_SETTINGS=' . base64_encode((string) json_encode($wanted)));
        putenv('SNIPE_IT_PROFILE_COLUMNS=' . $columns);
        putenv('SNIPE_IT_PROFILE_PROTECTED=' . base64_encode((string) json_encode(['administrator'])));

        ob_start();
        try {
            include dirname(__DIR__, 6) . '/roles/web-app-snipe-it/files/php/profile_at_risk.php';
        } finally {
            $printed = (string) ob_get_clean();
        }

        return $printed;
    }

    private static function columns(): string
    {
        return base64_encode((string) json_encode(self::COLUMNS));
    }

    public function testAnOldInstallationReportsTheAccountsWithValuesPeopleTypedIn(): void
    {
        $users = [
            self::user('biber', ['phone' => '+49 30 1', 'jobtitle' => 'Keeper', 'display_name' => 'Bea']),
            self::user('mapache', ['phone' => '+49 30 2']),
        ];

        $this->assertSame(
            '{"ldap_phone_field":2,"ldap_jobtitle":1,"ldap_display_name":1}',
            $this->report(self::UNMAPPED, $users, self::WANTED, self::columns())
        );
    }

    public function testANameSnipeItOnlyComputesIsNoValueSomebodyTypedIn(): void
    {
        $users = [self::user('biber', []), self::user('mapache', ['display_name' => ''])];

        $this->assertSame('{}', $this->report(self::UNMAPPED, $users, self::WANTED, self::columns()));
    }

    public function testAFieldTheInventoryLeavesUnmappedIsNotAtRisk(): void
    {
        $users = [self::user('biber', ['phone' => '+49 30 1', 'jobtitle' => 'Keeper'])];

        $this->assertSame(
            '{"ldap_jobtitle":1}',
            $this->report(self::UNMAPPED, $users, ['ldap_phone_field' => ''] + self::WANTED, self::columns())
        );
    }

    public function testTheSecondDeployFindsTheFieldsMappedAndReportsNothing(): void
    {
        $users = [self::user('biber', ['phone' => '+49 30 1', 'jobtitle' => 'Keeper'])];

        $this->assertSame('{}', $this->report(self::WANTED, $users, self::WANTED, self::columns()));
    }

    public function testADeletedAccountCountsBecauseTheSyncRestoresIt(): void
    {
        $users = [self::user('gone', ['phone' => '+49 30 1', 'deleted_at' => '2026-11-01 00:00:00'])];

        $this->assertSame('{"ldap_phone_field":1}', $this->report(self::UNMAPPED, $users, self::WANTED, self::columns()));
    }

    public function testEmptySeededAndProtectedAccountsDoNotCount(): void
    {
        $users = [
            self::user('biber', ['phone' => '', 'notes' => 'Works in the workshop']),
            self::user('demo', ['phone' => '+49 30 1', 'notes' => 'Created by DB seeder']),
            self::user('administrator', ['phone' => '+49 30 2', 'jobtitle' => 'Admin']),
        ];

        $this->assertSame('{}', $this->report(self::UNMAPPED, $users, self::WANTED, self::columns()));
    }

    public function testAMissingColumnMapFailsInsteadOfReportingNothing(): void
    {
        $this->expectExceptionMessage('SNIPE_IT_PROFILE_COLUMNS is not a base64 JSON list or object');

        $this->report(self::UNMAPPED, [], self::WANTED, '');
    }
}
