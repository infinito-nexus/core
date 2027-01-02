<?php

declare(strict_types=1);

namespace Infinito\Tests\Roles\WebAppEspocrm\Sync;

use PHPUnit\Framework\TestCase;
use RuntimeException;

use function Infinito\Espocrm\Sync\converge;

require_once dirname(__DIR__, 7) . '/roles/web-app-espocrm/files/php/sync/ensure_account.php';

final class Row
{
    private array $loaded = [];

    public function __construct(public array $values)
    {
    }

    public function isNew(): bool
    {
        return !isset($this->values['id']);
    }

    public function getId(): string
    {
        return $this->values['id'];
    }

    public function loadLinkMultipleField(string $field): void
    {
        $this->loaded[] = $field . 'Ids';
    }

    public function get(string $name): mixed
    {
        return str_ends_with($name, 'Ids') && !in_array($name, $this->loaded, true) ? null : $this->values[$name] ?? null;
    }

    public function set(array $values): void
    {
        $this->values = [...$this->values, ...$values];
    }
}

final class Entities
{
    public array $rows = ['User' => [], 'Role' => []];
    private string $kind = '';
    private array $where = [];

    public function getRDBRepository(string $kind): self
    {
        $this->kind = $kind;

        return $this;
    }

    public function where(array $where): self
    {
        $this->where = $where;

        return $this;
    }

    public function findOne(): ?Row
    {
        foreach ($this->rows[$this->kind] as $row) {
            if (array_intersect_key($row, $this->where) === $this->where) {
                return new Row($row);
            }
        }

        return null;
    }

    public function getNewEntity(string $kind): Row
    {
        $this->kind = $kind;

        return new Row([]);
    }

    public function saveEntity(Row $row): void
    {
        $kind = isset($row->values['userName']) ? 'User' : 'Role';
        $id = $row->values['id'] ?? strtolower($kind) . count($this->rows[$kind]);
        $row->values['id'] = $id;
        $this->rows[$kind][$id] = $row->values;
    }
}

final class EnsureAccountTest extends TestCase
{
    private const FIELDS = ['Account' => ['name', 'phoneNumber', 'website', 'erpnextNumber'], 'Contact' => ['lastName', 'description']];
    private const ACCESS = ['create' => 'yes', 'read' => 'all', 'edit' => 'all', 'delete' => 'no', 'stream' => 'no'];
    private const ORDER = [
        'userName' => 'sync-bot',
        'key' => 'secret',
        'role' => [
            'name' => 'Sync',
            'records' => [
                'Account' => ['access' => self::ACCESS, 'fields' => ['name', 'phoneNumber', 'erpnextNumber']],
                'Contact' => ['access' => self::ACCESS, 'fields' => ['lastName']],
            ],
        ],
    ];

    private function converge(Entities $entities, array $order = self::ORDER): bool
    {
        return converge($entities, static fn (string $kind): array => self::FIELDS[$kind], $order);
    }

    public function testTheAccountIsNoPersonAndHoldsNothingButItsOwnRole(): void
    {
        $entities = new Entities();

        $this->assertTrue($this->converge($entities));

        $user = $entities->rows['User']['user0'];
        $this->assertSame(['api', 'ApiKey', 'secret', true], [$user['type'], $user['authMethod'], $user['apiKey'], $user['isActive']]);
        $this->assertSame([['role0'], []], [$user['rolesIds'], $user['teamsIds']]);
    }

    public function testTheRoleMayNotDeleteAndSeesOnlyTheFieldsItNames(): void
    {
        $entities = new Entities();
        $this->converge($entities);

        $role = json_decode((string) json_encode($entities->rows['Role']['role0']), true);

        $this->assertSame(['Account' => self::ACCESS, 'Contact' => self::ACCESS], $role['data']);
        $closed = ['read' => 'no', 'edit' => 'no'];
        $this->assertSame(['Account' => ['website' => $closed], 'Contact' => ['description' => $closed]], $role['fieldData']);
    }

    public function testASecondRunChangesNothing(): void
    {
        $entities = new Entities();
        $this->converge($entities);
        $before = json_encode($entities->rows);

        $this->assertFalse($this->converge($entities));
        $this->assertSame($before, json_encode($entities->rows));
    }

    public function testRightsSomebodyAddedByHandAreTakenBack(): void
    {
        $entities = new Entities();
        $this->converge($entities);
        $entities->rows['Role']['role0']['data'] = (object) ['Account' => ['delete' => 'all'] + self::ACCESS, 'Contact' => self::ACCESS];
        $entities->rows['User']['user0']['rolesIds'] = ['role0', 'manager'];

        $this->assertTrue($this->converge($entities));

        $this->assertSame('no', ((array) $entities->rows['Role']['role0']['data'])['Account']['delete']);
        $this->assertSame(['role0'], $entities->rows['User']['user0']['rolesIds']);
    }

    public function testTheAccountOfAPersonIsNeverTakenOver(): void
    {
        $entities = new Entities();
        $entities->rows['User']['dora'] = ['id' => 'dora', 'userName' => 'sync-bot', 'type' => 'regular'];

        try {
            $this->converge($entities);
            $this->fail('the account was taken over');
        } catch (RuntimeException $error) {
            $this->assertStringContainsString('belongs to a person', $error->getMessage());
        }

        $this->assertSame('regular', $entities->rows['User']['dora']['type']);
        $this->assertSame([], $entities->rows['Role']);
    }

    public function testAFieldEspoCrmDoesNotHaveIsNamed(): void
    {
        $order = self::ORDER;
        $order['role']['records']['Contact']['fields'] = ['surname'];

        $this->expectExceptionMessage('EspoCRM has no field surname at Contact');

        $this->converge(new Entities(), $order);
    }
}
