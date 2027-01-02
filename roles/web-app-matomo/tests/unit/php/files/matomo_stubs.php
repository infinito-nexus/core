<?php
namespace Piwik {
    final class Config
    {
        private static ?self $instance = null;

        public array $database;

        public static function getInstance(): self
        {
            if (self::$instance === null) {
                self::$instance = new self();
                self::$instance->database = json_decode((string) getenv('STUB_DATABASE'), true);
            }
            return self::$instance;
        }

        public function forceSave(): void
        {
            echo 'SAVED ' . json_encode($this->database) . "\n";
        }
    }

    final class Common
    {
        public static function prefixTable(string $name): string
        {
            return "matomo_$name";
        }
    }

    final class Db
    {
        public static function fetchRow(string $query, array $parameters): array
        {
            return $parameters === ['matomo_user', 'login'] ? json_decode((string) getenv('STUB_LOGIN'), true) : [];
        }
    }

    final class FrontController
    {
        public static function getInstance(): self
        {
            return new self();
        }

        public function init(): void
        {
        }
    }
}

namespace Piwik\Application {
    final class Environment
    {
        public function __construct($environment)
        {
        }

        public function init(): void
        {
        }
    }
}
