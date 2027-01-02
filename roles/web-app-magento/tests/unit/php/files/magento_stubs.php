<?php

declare(strict_types=1);

namespace Infinito\Tests\Magento;

use Exception;

final class Database
{
    public array $accounts;

    private array $before = [];
    private int $level = 0;
    private bool $rolledBack = false;

    /**
     * @param list<array<string, int|string>> $accounts rows of admin_user
     * @param array<int, int> $grants role id by user id
     * @param list<int> $roles ids of the roles Magento can grant
     * @param list<string> $refuses usernames whose row the database refuses to write
     */
    public function __construct(
        array $accounts,
        public array $grants,
        public readonly array $roles = [1],
        public readonly array $refuses = [],
    ) {
        $this->accounts = array_column($accounts, null, 'user_id');
    }

    /**
     * @return array<string, array<string, int|string>> rows of admin_user by username
     */
    public function byUsername(): array
    {
        return array_column($this->accounts, null, 'username');
    }

    public function beginTransaction(): void
    {
        if ($this->level === 0) {
            $this->before = [$this->accounts, $this->grants];
        }
        ++$this->level;
    }

    public function commit(): void
    {
        if ($this->rolledBack) {
            throw new Exception('an inner transaction was rolled back');
        }
        --$this->level;
    }

    public function rollBack(): void
    {
        --$this->level;
        $this->rolledBack = $this->level > 0;
        if (!$this->rolledBack) {
            [$this->accounts, $this->grants] = $this->before;
        }
    }
}

final class Role
{
    public function __construct(private readonly ?int $id)
    {
    }

    public function getId(): ?int
    {
        return $this->id;
    }
}

final class User
{
    private array $data = [];
    private ?string $storedPassword = null;

    public function __construct(private readonly Database $database)
    {
    }

    public function loadByUsername(string $username): self
    {
        return $this->loadRow($this->database->byUsername()[$username] ?? null);
    }

    public function load(int $id): self
    {
        return $this->loadRow($this->database->accounts[$id] ?? null);
    }

    public function getId(): ?int
    {
        return $this->data['user_id'] ?? null;
    }

    public function setPassword(string $password): self
    {
        $this->data['password'] = $password;

        return $this;
    }

    public function setData(array $data): self
    {
        $this->data = $data;

        return $this;
    }

    public function setRoleId(int $roleId): self
    {
        $this->data['role_id'] = $roleId;

        return $this;
    }

    public function getRole(): Role
    {
        return new Role($this->database->grants[$this->getId()] ?? null);
    }

    public function getResource(): Database
    {
        return $this->database;
    }

    public function save(): self
    {
        $this->database->beginTransaction();
        try {
            $this->hashChangedPassword();
            $this->writeRow();
            $this->grantRole();
        } catch (Exception $error) {
            $this->database->rollBack();
            throw $error;
        }
        $this->database->commit();

        return $this;
    }

    private function loadRow(?array $row): self
    {
        $this->data = $row ?? [];
        $this->storedPassword = $row['password'] ?? null;

        return $this;
    }

    private function hashChangedPassword(): void
    {
        if ($this->data['password'] === $this->storedPassword) {
            return;
        }
        if (!preg_match('/[a-z].*\d|\d.*[a-z]/iu', $this->data['password'])) {
            throw new Exception('the password lacks a letter or a digit');
        }
        $this->data['password'] = 'hashed:' . $this->data['password'];
    }

    private function writeRow(): void
    {
        if (in_array($this->data['username'], $this->database->refuses, true)) {
            throw new Exception('the database refuses the row');
        }
        foreach ($this->database->accounts as $id => $row) {
            if ($row['email'] === $this->data['email'] && $id !== $this->getId()) {
                throw new Exception('another account holds this email address');
            }
        }
        $this->data['user_id'] ??= max(array_keys($this->database->accounts)) + 1;
        $this->database->accounts[$this->getId()] = array_diff_key($this->data, ['role_id' => true]);
    }

    private function grantRole(): void
    {
        if (in_array($this->data['role_id'] ?? null, $this->database->roles, true)) {
            $this->database->grants[$this->getId()] = $this->data['role_id'];
        }
    }
}

final class UserFactory
{
    public function __construct(private readonly Database $database)
    {
    }

    public function create(): User
    {
        return new User($this->database);
    }
}
