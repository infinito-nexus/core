<?php

declare(strict_types=1);

namespace Infinito\Tests\Espocrm;

use Closure;
use RuntimeException;
use Throwable;

final class UserRow
{
    /**
     * @param array<string, int|string|bool> $values columns by name
     */
    public function __construct(public array $values = [])
    {
    }

    public function setUserName(string $userName): void
    {
        $this->set('userName', $userName);
    }

    public function setType(string $type): void
    {
        $this->set('type', $type);
    }

    public function isAdmin(): bool
    {
        return in_array($this->values['type'], ['admin', 'super-admin'], true);
    }

    public function setLastName(string $lastName): void
    {
        $this->set('lastName', $lastName);
    }

    public function set(string $name, string $value): void
    {
        $this->values[$name] = $value;
    }
}

final class PasswordHash
{
    public function hash(string $password): string
    {
        return "hashed:$password";
    }
}

final class UserQuery
{
    public function __construct(private readonly array $rows, private readonly array $where)
    {
    }

    public function find(): \Generator
    {
        foreach ($this->rows as $row) {
            if (array_udiff_assoc($this->where, $row, strcasecmp(...)) === []) {
                yield new UserRow($row);
            }
        }
    }

    public function findOne(): ?UserRow
    {
        return $this->find()->current();
    }
}

final class EntityManager
{
    public array $rows;

    /**
     * @param list<array<string, int|string|bool>> $rows accounts, each with a column id
     * @param string $refuses username whose row the database refuses to write
     * @param string $demotes username EspoCRM stores as a regular account
     */
    public function __construct(
        array $rows,
        private readonly string $refuses = '',
        private readonly string $demotes = '',
    ) {
        $this->rows = array_column($rows, null, 'id');
    }

    public function getRDBRepositoryByClass(string $class): self
    {
        return $this;
    }

    public function getTransactionManager(): self
    {
        return $this;
    }

    public function run(Closure $function): mixed
    {
        $before = $this->rows;
        try {
            return $function();
        } catch (Throwable $error) {
            $this->rows = $before;
            throw $error;
        }
    }

    public function where(array $where): UserQuery
    {
        return new UserQuery($this->rows, $where);
    }

    public function getNew(): UserRow
    {
        return new UserRow(['id' => 'new', 'isActive' => true]);
    }

    public function saveEntity(UserRow $user): void
    {
        $row = $user->values;
        if ($row['userName'] === $this->refuses) {
            throw new RuntimeException('the database refuses the row');
        }
        $this->rows[$row['id']] = $row['userName'] === $this->demotes ? ['type' => 'regular'] + $row : $row;
    }
}
