<?php

declare(strict_types=1);

namespace Drupal\Core\Extension\Requirement {
    enum RequirementSeverity: int
    {
        case OK = 0;
        case Warning = 1;
        case Error = 2;

        public static function convertLegacyIntSeveritiesToEnums(array &$requirements, string $caller): void
        {
            foreach ($requirements as &$requirement) {
                if (is_int($requirement['severity'] ?? null)) {
                    $requirement['severity'] = self::from($requirement['severity']);
                }
            }
        }
    }
}

namespace Drupal\Core\Update {
    final readonly class DatabaseUpdate
    {
        public function __construct(private array $requirements)
        {
        }

        public function getRequirements(): array
        {
            return $this->requirements;
        }
    }
}

namespace Drush\Drupal {
    final class DrupalUtil
    {
        public static function drushRender(string|array $data): string
        {
            return (is_array($data) ? $data['#markup'] : $data) . "\n";
        }
    }
}

namespace {
    final class Drupal
    {
        public static array $requirements = [];
        private static array $services = [];

        public static function loadUpdates(): void
        {
            self::$services['Drupal\Core\Update\DatabaseUpdate'] = new Drupal\Core\Update\DatabaseUpdate(self::$requirements);
        }

        public static function service(string $id): object
        {
            return self::$services[$id];
        }
    }
}
