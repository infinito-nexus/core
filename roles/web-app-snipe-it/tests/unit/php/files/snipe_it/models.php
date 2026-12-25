<?php

declare(strict_types=1);

namespace App\Models;

final class Setting
{
    public static array $row = [];

    public static function getSettings(): self
    {
        return new self();
    }

    public function getRawOriginal(string $column): ?string
    {
        return self::$row[$column];
    }
}

final class User
{
    public static array $rows = [];

    /**
     * @param array<string, string|null> $row the stored columns of the account
     */
    private function __construct(private readonly array $row)
    {
    }

    public static function withTrashed(): object
    {
        return new class (array_map(static fn (array $row): self => new self($row), self::$rows)) {
            /**
             * @param list<User> $users the accounts the query finds
             */
            public function __construct(private readonly array $users)
            {
            }

            public function get(): array
            {
                return $this->users;
            }
        };
    }

    public function __get(string $column): ?string
    {
        return $column === 'display_name' ? $this->row[$column] ?: 'First Last' : $this->row[$column];
    }

    public function getRawOriginal(string $column): ?string
    {
        return $this->row[$column];
    }
}
