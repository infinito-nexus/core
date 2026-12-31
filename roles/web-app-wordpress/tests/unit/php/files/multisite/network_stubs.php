<?php

final class WP_CLI
{
    public static function runcommand(string $command, array $options): string
    {
        $settings = ['DB_USER' => 'wp', 'DB_PASSWORD' => 'probe', 'DB_NAME' => 'wp', 'table_prefix' => 'blog_']
            + ['DB_HOST' => (string) getenv('STUB_HOST')];

        return $settings[substr($command, strlen('config get '))] . "\n";
    }
}

final class DatabaseStub
{
    public function __construct(string $host, string $user, string $password, string $name, int $port)
    {
        if ("{$host}:{$port}" !== getenv('STUB_LISTENS')) {
            throw new RuntimeException("no database at {$host}:{$port}");
        }
    }

    public function real_escape_string(string $text): string
    {
        return addslashes($text);
    }

    public function query(string $statement): object
    {
        $tables = json_decode((string) getenv('STUB_TABLES'), true);
        $table = preg_match('/blog_[a-z]+/', $statement, $match) ? $match[0] : '';
        $rows = isset($tables[$table]) ? [$tables[$table]] : [];

        return new class ($rows) {
            public int $num_rows;

            public function __construct(private array $rows)
            {
                $this->num_rows = count($rows);
            }

            public function fetch_row(): ?array
            {
                return $this->rows[0] ?: null;
            }
        };
    }
}
