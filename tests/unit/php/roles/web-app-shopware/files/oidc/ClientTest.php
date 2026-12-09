<?php

declare(strict_types=1);

use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;

final class ClientTest extends TestCase
{
    private const DAL = '/roles/web-app-shopware/files/php/dal.php';

    private const SCRIPT = '/roles/web-app-shopware/files/php/oidc/client.php';

    private const CLIENT = 'heptacom_admin_open_auth_client';

    private const RULE = 'heptacom_admin_open_auth_client_rule';

    private const CONDITION = 'heptacom_admin_open_auth_client_rule_condition';

    private const MANAGED = 'a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1';

    private const PLANTED = 'b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2b2';

    private const FOREIGN = 'c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3';

    private const USER_KEY = 'heptacom_admin_open_auth_user_key';

    private const ADMIN_ID = 'e4e4e4e4e4e4e4e4e4e4e4e4e4e4e4e4';

    private const OTHER_ID = 'f5f5f5f5f5f5f5f5f5f5f5f5f5f5f5f5';

    private const SUBJECT = '0f0e0d0c-0b0a-4908-8706-050403020100';

    private const OTHER_SUBJECT = '9a8b7c6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d';

    private const STUB = <<<'PHP'
        <?php
        function dal(string $operation, string $entity, array $argument): array
        {
            $GLOBALS['STUB']['calls'][] = [$operation, $entity, $argument];

            return $operation === 'search' ? (array_shift($GLOBALS['STUB']['responses']) ?? []) : [];
        }

        $GLOBALS['STUB'] = [
            'calls' => [],
            'responses' => json_decode((string) getenv('STUB_RESPONSES'), true),
        ];
        register_shutdown_function(static function (): void {
            file_put_contents((string) getenv('STUB_LOG'), json_encode($GLOBALS['STUB']['calls']));
        });
        PHP;

    /**
     * @return array<string, string> the environment the read task hands the script
     */
    private static function environment(): array
    {
        return [
            'SHOPWARE_ROOT' => '/var/www/html',
            'APP_ENV' => 'prod',
            'OIDC_CLIENT_MODE' => 'read',
            'OIDC_CLIENT_SETTINGS' => (string) json_encode(['name' => 'Keycloak', 'clientId' => 'shopware']),
        ];
    }

    /**
     * @return array<string, string> the environment the write task hands the script
     */
    private static function writeEnvironment(): array
    {
        $environment = self::environment() + [
            'OIDC_CLIENT_SECRET' => 'keycloak-client-secret',
            'RBAC_GROUP_CLAIM' => 'groups',
            'RBAC_GROUP_ADMIN' => '/roles/web-app-shopware/administrator',
            'RBAC_GROUP_EDITOR' => '/roles/web-app-shopware/editor',
            'ACL_EDITOR_ROLE_NAME' => 'Editor',
            'ACL_EDITOR_PRIVILEGES' => (string) json_encode(['product:read', 'product:update', 'product:read']),
            'ADMIN_USER' => 'administrator',
            'OIDC_ADMIN_SUBJECT' => self::SUBJECT,
        ];
        unset($environment['OIDC_CLIENT_MODE']);

        return $environment;
    }

    /**
     * @param list<list<array<string, mixed>>> $responses the client, condition and rule searches of the write
     * @param list<array<string, mixed>> $admins the users the search for ADMIN_USER returns
     * @param list<array<string, mixed>> $adminKeys the Keycloak links the admin holds
     * @param list<array<string, mixed>> $subjectKeys the Keycloak links of OIDC_ADMIN_SUBJECT
     * @return list<list<array<string, mixed>>> every search answer of one write run, in call order
     */
    private static function linking(
        array $responses,
        ?array $admins = null,
        array $adminKeys = [],
        array $subjectKeys = []
    ): array {
        return [
            ...array_pad($responses, 4, []),
            $admins ?? [['id' => self::ADMIN_ID, 'username' => 'administrator']],
            $adminKeys,
            $subjectKeys,
        ];
    }

    /**
     * @param string $userId the linked Shopware user
     * @param string $subject the linked Keycloak user id
     * @return array<string, string> a stored link as the DAL search returns it
     */
    private static function userKey(string $userId, string $subject): array
    {
        return ['id' => md5("{$userId}:{$subject}"), 'userId' => $userId, 'primaryKey' => $subject];
    }

    /**
     * @param list<array{0: string, 1: string, 2: array<string, mixed>}> $calls the recorded DAL calls
     * @return list<array{0: string, 1: string, 2: array<string, mixed>}> the writes to the user links
     */
    private static function linkWrites(array $calls): array
    {
        return array_values(array_filter(
            $calls,
            static fn (array $call): bool => $call[0] !== 'search' && $call[1] === self::USER_KEY
        ));
    }

    /**
     * @param string $id the client id
     * @param string $provider the client's provider
     * @return array<string, mixed> a stored client row as the DAL search returns it
     */
    private static function client(string $id, string $provider): array
    {
        return ['id' => $id, 'provider' => $provider, 'name' => "client {$id}", 'config' => ['clientId' => "stored-{$id}"]];
    }

    /**
     * @param array<string, string> $environment the script's environment
     * @param list<list<array<string, mixed>>> $responses the rows each successive DAL search returns
     * @return array{0: string, 1: string, 2: int, 3: list<array{0: string, 1: string, 2: array<string, mixed>}>}
     *         stdout, stderr, exit code and the recorded DAL calls
     */
    private function runScript(array $environment, array $responses): array
    {
        $root = sys_get_temp_dir() . '/shopware-client-' . bin2hex(random_bytes(8));
        mkdir($root);
        file_put_contents("$root/stub.php", self::STUB);

        $head = rtrim((string) file_get_contents(dirname(__DIR__, 7) . self::DAL));
        foreach (['dal', 'container'] as $function) {
            $head = str_replace("function {$function}(", "function unused_{$function}(", $head, $replaced);
            $this->assertSame(1, $replaced, "dal.php MUST reach Shopware through exactly one {$function}() function");
        }
        $source = $head . "\n" . (string) file_get_contents(dirname(__DIR__, 7) . self::SCRIPT);

        $process = proc_open(
            [PHP_BINARY, '-d', "auto_prepend_file=$root/stub.php"],
            [0 => ['pipe', 'r'], 1 => ['pipe', 'w'], 2 => ['pipe', 'w']],
            $pipes,
            null,
            $environment + [
                'STUB_RESPONSES' => json_encode($responses),
                'STUB_LOG' => "$root/log.json",
                'PATH' => (string) getenv('PATH'),
            ]
        );
        fwrite($pipes[0], $source);
        fclose($pipes[0]);
        $stdout = (string) stream_get_contents($pipes[1]);
        $stderr = (string) stream_get_contents($pipes[2]);
        fclose($pipes[1]);
        fclose($pipes[2]);
        $code = proc_close($process);

        $calls = json_decode((string) file_get_contents("$root/log.json"), true);
        unlink("$root/log.json");
        unlink("$root/stub.php");
        rmdir($root);

        return [$stdout, $stderr, $code, $calls];
    }

    /**
     * @param list<array{0: string, 1: string, 2: array<string, mixed>}> $calls the recorded DAL calls
     * @return list<string> the "<operation> <entity> <id>" of every write
     */
    private static function writes(array $calls): array
    {
        return array_values(array_map(
            static fn (array $call): string => "{$call[0]} {$call[1]} {$call[2]['id']}",
            array_filter($calls, static fn (array $call): bool => $call[0] !== 'search')
        ));
    }

    public function testTheReadReportsTheOldestKeycloakClientWithoutWriting(): void
    {
        [$stdout, $stderr, $code, $calls] = $this->runScript(
            self::environment(),
            [[self::client(self::PLANTED, 'microsoft_azure_oidc'), self::client(self::MANAGED, 'open_id_connect')]]
        );

        $this->assertSame(0, $code, $stderr);
        $this->assertSame([['search', self::CLIENT, []]], $calls);
        $this->assertSame(
            ['settings' => ['name' => 'client ' . self::MANAGED, 'clientId' => 'stored-' . self::MANAGED]],
            json_decode($stdout, true)
        );
    }

    public function testUnmanagedClientsOfAnyProviderSurviveTheWrite(): void
    {
        [, $stderr, $code, $calls] = $this->runScript(
            self::writeEnvironment(),
            self::linking([
                [
                    self::client(self::FOREIGN, 'microsoft_azure_oidc'),
                    self::client(self::MANAGED, 'open_id_connect'),
                    self::client(self::PLANTED, 'open_id_connect'),
                ],
            ])
        );

        $this->assertSame(0, $code, $stderr);
        $writes = self::writes($calls);
        $this->assertSame('update ' . self::CLIENT . ' ' . self::MANAGED, $writes[0]);
        $this->assertSame([], array_values(array_filter($writes, static fn (string $write): bool => str_starts_with($write, 'delete ' . self::CLIENT . ' '))));
        $this->assertNotContains('update ' . self::CLIENT . ' ' . self::FOREIGN, $writes);
    }

    public function testNegativeControlTheManagedClientsPlantedRuleAndConditionAreDeleted(): void
    {
        $rules = [['id' => 'feedfeedfeedfeedfeedfeedfeedfeed', 'clientId' => self::MANAGED]];
        [, $stderr, $code, $calls] = $this->runScript(
            self::writeEnvironment(),
            self::linking([
                [self::client(self::FOREIGN, 'microsoft_azure_oidc'), self::client(self::MANAGED, 'open_id_connect')],
                [['id' => 'dddddddddddddddddddddddddddddddd']],
                [],
                $rules,
            ])
        );

        $this->assertSame(0, $code, $stderr);
        $writes = self::writes($calls);
        $this->assertSame('update ' . self::CLIENT . ' ' . self::MANAGED, $writes[0]);
        $this->assertNotContains('delete ' . self::CLIENT . ' ' . self::FOREIGN, $writes);
        $this->assertContains('delete ' . self::CONDITION . ' dddddddddddddddddddddddddddddddd', $writes);
        $this->assertContains('delete ' . self::RULE . ' feedfeedfeedfeedfeedfeedfeedfeed', $writes);
        $upserted = array_values(array_filter($calls, static fn (array $call): bool => $call[0] === 'upsert' && $call[1] === self::RULE));
        $this->assertCount(2, $upserted);
        foreach ($upserted as $call) {
            $this->assertSame(self::MANAGED, $call[2]['clientId']);
            $this->assertCount(1, $call[2]['conditions']);
        }
        $this->assertSame([true, false], array_map(static fn (array $call): bool => $call[2]['actionConfig']['userBecomeAdmin'], $upserted));
        $this->assertSame([md5('web-app-shopware:acl-role:editor')], $upserted[1][2]['actionConfig']['aclRoleIds']);
    }

    public function testTheEditorAclRoleIsEnsuredUnderAStableIdWithDeduplicatedPrivileges(): void
    {
        [, $stderr, $code, $calls] = $this->runScript(self::writeEnvironment(), self::linking([]));

        $this->assertSame(0, $code, $stderr);
        $roles = array_values(array_filter($calls, static fn (array $call): bool => $call[1] === 'acl_role'));
        $this->assertCount(1, $roles);
        $this->assertSame('upsert', $roles[0][0]);
        $this->assertSame(md5('web-app-shopware:acl-role:editor'), $roles[0][2]['id']);
        $this->assertSame('Editor', $roles[0][2]['name']);
        $this->assertSame(['product:read', 'product:update'], $roles[0][2]['privileges']);
    }

    public function testNegativeControlAnInstallWithoutAnyClientCreatesOneAndDeletesNothing(): void
    {
        [, $stderr, $code, $calls] = $this->runScript(self::writeEnvironment(), self::linking([]));

        $this->assertSame(0, $code, $stderr);
        $writes = self::writes($calls);
        $this->assertSame(
            ['create ' . self::CLIENT . ' ' . md5('web-app-shopware:client')],
            array_slice($writes, 0, 1)
        );
        $this->assertSame([], array_values(array_filter($writes, static fn (string $write): bool => str_starts_with($write, 'delete '))));
    }

    /**
     * @return array<string, array{0: list<list<array<string, mixed>>>, 1: string}> the stored client rows and the
     *         "<operation> <id>" the client write MUST use
     */
    public static function storedClients(): array
    {
        $stable = md5('web-app-shopware:client');

        return [
            'fresh install' => [[[]], "create {$stable}"],
            'managed client' => [[[self::client(self::MANAGED, 'open_id_connect')]], 'update ' . self::MANAGED],
            'stable id under another provider' => [[[self::client($stable, 'microsoft_azure_oidc')]], "update {$stable}"],
        ];
    }

    #[DataProvider('storedClients')]
    public function testTheClientIsCreatedOrUpdatedButNeverUpserted(array $responses, string $expected): void
    {
        [, $stderr, $code, $calls] = $this->runScript(self::writeEnvironment(), self::linking($responses));

        $this->assertSame(0, $code, $stderr);
        $clientWrites = array_values(array_filter(self::writes($calls), static fn (string $write): bool => str_contains($write, ' ' . self::CLIENT . ' ')));
        $this->assertSame([str_replace(' ', ' ' . self::CLIENT . ' ', $expected)], $clientWrites);
        $this->assertSame('open_id_connect', $calls[1][2]['provider']);
    }

    public function testTheClientSecretOnlyReachesTheClientConfig(): void
    {
        [$stdout, $stderr, $code, $calls] = $this->runScript(self::writeEnvironment(), self::linking([]));

        $this->assertSame(0, $code, $stderr);
        $this->assertSame('keycloak-client-secret', $calls[1][2]['config']['clientSecret']);
        $this->assertStringNotContainsString('keycloak-client-secret', $stdout . $stderr);
    }

    public function testNegativeControlAWriteWithoutTheEditorRoleNameWritesNothing(): void
    {
        $environment = self::writeEnvironment();
        unset($environment['ACL_EDITOR_ROLE_NAME']);

        [, $stderr, $code, $calls] = $this->runScript($environment, [[self::client(self::MANAGED, 'open_id_connect')]]);

        $this->assertSame(1, $code);
        $this->assertStringContainsString('missing env ACL_EDITOR_ROLE_NAME', $stderr);
        $this->assertSame([], self::writes($calls));
    }

    public function testNegativeControlAnEmptyPrivilegeListWritesNothing(): void
    {
        $environment = ['ACL_EDITOR_PRIVILEGES' => '[]'] + self::writeEnvironment();

        [, $stderr, $code, $calls] = $this->runScript($environment, [[self::client(self::MANAGED, 'open_id_connect')]]);

        $this->assertSame(1, $code);
        $this->assertStringContainsString('ACL_EDITOR_PRIVILEGES must be a non-empty JSON list', $stderr);
        $this->assertSame([], self::writes($calls));
    }

    public function testAnUnlinkedAdminIsLinkedToItsKeycloakUser(): void
    {
        [$stdout, $stderr, $code, $calls] = $this->runScript(self::writeEnvironment(), self::linking([]));

        $this->assertSame(0, $code, $stderr);
        $links = self::linkWrites($calls);
        $this->assertCount(1, $links);
        $this->assertSame('create', $links[0][0]);
        $this->assertSame(
            ['clientId' => md5('web-app-shopware:client'), 'userId' => self::ADMIN_ID, 'primaryKey' => self::SUBJECT],
            array_diff_key($links[0][2], ['id' => true])
        );
        $this->assertStringContainsString('linked administrator', $stdout);
    }

    public function testASecondRunWritesNoLink(): void
    {
        $link = self::userKey(self::ADMIN_ID, self::SUBJECT);
        [$stdout, $stderr, $code, $calls] = $this->runScript(
            self::writeEnvironment(),
            self::linking([], null, [$link], [$link])
        );

        $this->assertSame(0, $code, $stderr);
        $this->assertSame([], self::linkWrites($calls));
        $this->assertStringNotContainsString('linked', $stdout);
    }

    public function testTheKeycloakUserOfTheAdminIsTakenFromAnyOtherAccount(): void
    {
        $foreign = self::userKey(self::OTHER_ID, self::SUBJECT);
        [, $stderr, $code, $calls] = $this->runScript(
            self::writeEnvironment(),
            self::linking([], null, [], [$foreign])
        );

        $this->assertSame(0, $code, $stderr);
        $this->assertSame(
            ['delete ' . $foreign['id'], 'create ' . self::ADMIN_ID],
            array_map(
                static fn (array $call): string => $call[0] . ' ' . ($call[0] === 'delete' ? $call[2]['id'] : $call[2]['userId']),
                self::linkWrites($calls)
            )
        );
    }

    public function testNegativeControlAnAdminLinkedToAnotherKeycloakUserIsRefusedWithoutALinkWrite(): void
    {
        [, $stderr, $code, $calls] = $this->runScript(
            self::writeEnvironment(),
            self::linking([], null, [self::userKey(self::ADMIN_ID, self::OTHER_SUBJECT)])
        );

        $this->assertSame(1, $code);
        $this->assertStringContainsString('linked to another Keycloak user', $stderr);
        $this->assertSame([], self::linkWrites($calls));
    }

    public function testNegativeControlAMissingAdminIsRefused(): void
    {
        [, $stderr, $code, $calls] = $this->runScript(self::writeEnvironment(), self::linking([], []));

        $this->assertSame(1, $code);
        $this->assertStringContainsString('no Shopware user named administrator', $stderr);
        $this->assertSame([], self::linkWrites($calls));
    }

    public function testTheScriptsHoldNoApiCredentialAndNoHttpClient(): void
    {
        $dal = self::codeTokens(self::DAL);

        foreach ([...$dal, ...self::codeTokens(self::SCRIPT)] as $token) {
            if (in_array($token[0], [T_STRING, T_NAME_QUALIFIED, T_NAME_FULLY_QUALIFIED], true)) {
                $this->assertStringStartsNotWith('curl_', ltrim($token[1], '\\'), $token[1]);
            }
            if (in_array($token[0], [T_CONSTANT_ENCAPSED_STRING, T_ENCAPSED_AND_WHITESPACE], true)) {
                foreach (['INTEGRATION_', 'oauth/token', 'grant_type', 'ADMIN_PASSWORD'] as $needle) {
                    $this->assertStringNotContainsString($needle, $token[1], $needle);
                }
            }
        }
        $this->assertContains('Context::createCLIContext(', self::staticCalls($dal));
    }

    /**
     * @param string $script script path below the repository root
     * @return list<array{0: int, 1: string}|string> the script's PHP tokens without whitespace and comments
     */
    private static function codeTokens(string $script): array
    {
        return array_values(array_filter(
            token_get_all((string) file_get_contents(dirname(__DIR__, 7) . $script)),
            static fn ($token): bool => !is_array($token)
                || !in_array($token[0], [T_WHITESPACE, T_COMMENT, T_DOC_COMMENT], true)
        ));
    }

    /**
     * @param list<array{0: int, 1: string}|string> $tokens PHP tokens without whitespace and comments
     * @return list<string> the "<Class>::<method>(" of every static call, the class without its namespace
     */
    private static function staticCalls(array $tokens): array
    {
        $calls = [];
        foreach (array_keys($tokens) as $index) {
            [$class, $colons, $method, $open] = array_slice($tokens, $index, 4) + [null, null, null, null];
            if (
                is_array($class) && in_array($class[0], [T_STRING, T_NAME_QUALIFIED, T_NAME_FULLY_QUALIFIED], true)
                && is_array($colons) && $colons[0] === T_DOUBLE_COLON
                && is_array($method) && $method[0] === T_STRING
                && $open === '('
            ) {
                $segments = explode('\\', $class[1]);
                $calls[] = end($segments) . '::' . $method[1] . '(';
            }
        }

        return $calls;
    }
}
