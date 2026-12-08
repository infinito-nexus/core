<?php

declare(strict_types=1);

use Infinito\Shopware\Oidc\Api;
use PHPUnit\Framework\TestCase;

use function Infinito\Shopware\Oidc\ensureClient;
use function Infinito\Shopware\Oidc\linkAdmin;

require_once dirname(__DIR__, 7) . '/roles/web-app-shopware/files/php/oidc/client.php';

final class ShopwareFakeApi implements Api
{
    public array $writes = [];

    /**
     * @param array<string, list<array<string, mixed>>> $records admin API records keyed by entity
     */
    public function __construct(public array $records = [])
    {
    }

    public function search(string $entity, array $filter): array
    {
        return array_values(array_filter(
            $this->records[$entity] ?? [],
            static fn (array $record): bool => array_intersect_assoc($filter, $record) === $filter
        ));
    }

    public function create(string $entity, array $payload): void
    {
        $this->writes[] = ['create', $entity];
        $this->records[$entity][] = ['id' => $payload['id'] ?? bin2hex(random_bytes(16))] + $payload;
    }

    public function update(string $entity, string $id, array $payload): void
    {
        $this->writes[] = ['update', $entity];
        foreach ($this->records[$entity] as $index => $record) {
            if ($record['id'] === $id) {
                $this->records[$entity][$index] = $payload + $record;
            }
        }
    }

    public function delete(string $entity, string $id): void
    {
        $this->writes[] = ['delete', $entity];
        $this->records[$entity] = array_values(array_filter(
            $this->records[$entity],
            static fn (array $record): bool => $record['id'] !== $id
        ));
    }
}

final class ClientTest extends TestCase
{
    private const USER_KEY = 'heptacom-admin-open-auth-user-key';

    private const RULE = 'heptacom-admin-open-auth-client-rule';

    private const CLIENT_ID = 'a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1a1';

    private const ADMIN_ID = 'e4e4e4e4e4e4e4e4e4e4e4e4e4e4e4e4';

    private const OTHER_ID = 'c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3c3';

    private const SUBJECT = '0f0e0d0c-0b0a-4908-8706-050403020100';

    private const OTHER_SUBJECT = '9a8b7c6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d';

    /**
     * @param list<array<string, mixed>> $userKeys the stored links between users and Keycloak identities
     */
    private static function shop(array $userKeys = []): ShopwareFakeApi
    {
        return new ShopwareFakeApi([
            'user' => [
                ['id' => self::ADMIN_ID, 'username' => 'administrator'],
                ['id' => self::OTHER_ID, 'username' => 'mallory'],
            ],
            self::USER_KEY => $userKeys,
        ]);
    }

    private static function key(string $userId, string $subject): array
    {
        return ['id' => bin2hex(random_bytes(16)), 'clientId' => self::CLIENT_ID, 'userId' => $userId, 'primaryKey' => $subject];
    }

    /**
     * @return list<string> the user ids the Keycloak identity of the admin signs in to
     */
    private static function holdersOfTheSubject(ShopwareFakeApi $api): array
    {
        return array_column($api->search(self::USER_KEY, ['clientId' => self::CLIENT_ID, 'primaryKey' => self::SUBJECT]), 'userId');
    }

    public function testAnUnlinkedAdminSignsInToItsOwnAccount(): void
    {
        $api = self::shop();

        linkAdmin($api, self::CLIENT_ID, 'administrator', self::SUBJECT);

        self::assertSame([self::ADMIN_ID], self::holdersOfTheSubject($api));
    }

    public function testASecondRunWritesNothing(): void
    {
        $api = self::shop([self::key(self::ADMIN_ID, self::SUBJECT)]);

        self::assertSame([], linkAdmin($api, self::CLIENT_ID, 'administrator', self::SUBJECT));
        self::assertSame([], $api->writes);
    }

    public function testTheKeycloakUserOfTheAdminIsTakenFromAnyOtherAccount(): void
    {
        $api = self::shop([self::key(self::OTHER_ID, self::SUBJECT)]);

        linkAdmin($api, self::CLIENT_ID, 'administrator', self::SUBJECT);

        self::assertSame([self::ADMIN_ID], self::holdersOfTheSubject($api));
    }

    public function testAnAdminLinkedToAnotherKeycloakUserIsRefusedWithoutAWrite(): void
    {
        $api = self::shop([self::key(self::ADMIN_ID, self::OTHER_SUBJECT)]);

        try {
            linkAdmin($api, self::CLIENT_ID, 'administrator', self::SUBJECT);
            self::fail('the admin was linked to a second Keycloak user');
        } catch (RuntimeException $error) {
            self::assertStringContainsString('another Keycloak user', $error->getMessage());
        }
        self::assertSame([], $api->writes);
    }

    public function testAMissingAdminIsRefused(): void
    {
        $this->expectException(RuntimeException::class);

        linkAdmin(self::shop(), self::CLIENT_ID, 'nobody', self::SUBJECT);
    }

    public function testTheAdminRuleGrantsTheAdminFlagWithoutAManualAcknowledgement(): void
    {
        $api = new ShopwareFakeApi();

        $clientId = ensureClient($api, 'https://auth.example.test/', 'http://keycloak:8080', 'infinito', 'shopware', 'secret');

        $rules = $api->search(self::RULE, ['clientId' => $clientId]);
        self::assertCount(1, $rules);
        self::assertTrue($rules[0]['actionConfig']['userBecomeAdmin']);
        self::assertTrue($rules[0]['actionConfig']['unconditionalAdminAcknowledged']);
    }

    public function testASecondRunUpdatesTheClientAndItsRuleInPlace(): void
    {
        $api = new ShopwareFakeApi();

        $first = ensureClient($api, 'https://auth.example.test', 'http://keycloak:8080', 'infinito', 'shopware', 'old');
        $second = ensureClient($api, 'https://auth.example.test', 'http://keycloak:8080', 'infinito', 'shopware', 'new');

        self::assertSame($first, $second);
        self::assertCount(1, $api->records['heptacom-admin-open-auth-client']);
        self::assertCount(1, $api->records[self::RULE]);
        self::assertSame('new', $api->records['heptacom-admin-open-auth-client'][0]['config']['clientSecret']);
    }
}
