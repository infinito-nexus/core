<?php

/**
 * Stand-ins for the classes of Matomo that MatomoStore calls.
 *
 * MatomoWorld is the installation they serve: one JSON file named in MATOMO_WORLD, so that core:archive changes it from a
 * process of its own. Db knows one SELECT on one table whose conditions compare a column with a bound value. Option reads
 * a value once and keeps it, Config holds the file as it was when the object was made and writes all of it back; both do
 * so like the originals.
 */

declare(strict_types=1);

namespace {
    final class MatomoWorld
    {
        public static function read(): array
        {
            return json_decode((string) file_get_contents((string) getenv('MATOMO_WORLD')), true, 512, JSON_THROW_ON_ERROR);
        }

        public static function write(array $world): void
        {
            file_put_contents((string) getenv('MATOMO_WORLD'), json_encode($world, JSON_THROW_ON_ERROR));
        }

        public static function change(array $changes): void
        {
            self::write(array_replace_recursive(self::read(), $changes));
        }
    }
}

namespace Piwik {
    final class Piwik
    {
        public static array $idPeriods = ['day' => 1, 'week' => 2, 'month' => 3, 'year' => 4, 'range' => 5];
    }

    final class Common
    {
        public static function prefixTable(string $table): string
        {
            return "matomo_$table";
        }
    }

    final class Date
    {
        private function __construct(private \DateTimeImmutable $moment, private string $zone)
        {
        }

        public static function factory(int|string $moment, string $zone = 'UTC'): self
        {
            return new self(new \DateTimeImmutable(is_int($moment) ? "@$moment" : "$moment UTC"), $zone);
        }

        public function setTimezone(string $zone): self
        {
            return new self($this->moment, $zone);
        }

        public function toString(string $format = 'Y-m-d'): string
        {
            return $this->moment->setTimezone(new \DateTimeZone($this->zone))->format($format);
        }

        public function getDateStartUTC(): string
        {
            return $this->utc('00:00:00');
        }

        public function getDateEndUTC(): string
        {
            return $this->utc('23:59:59');
        }

        private function utc(string $time): string
        {
            return (new \DateTimeImmutable($this->moment->format('Y-m-d') . " $time", new \DateTimeZone($this->zone)))
                ->setTimezone(new \DateTimeZone('UTC'))
                ->format('Y-m-d H:i:s');
        }
    }

    final class Site
    {
        public static function getTimezoneFor(int $site): string
        {
            return \MatomoWorld::read()['sites'][$site];
        }
    }

    final class Segment
    {
        public function __construct(private string $definition, array $sites)
        {
            if (!self::isAvailable($definition, $sites)) {
                throw new \LogicException("no website knows $definition");
            }
        }

        public static function isAvailable(string $definition, array $sites): bool
        {
            return !in_array($definition, \MatomoWorld::read()['unknown_segments'], true);
        }

        public static function getSegmentHash(string $definition): string
        {
            return $definition === '' ? '' : md5($definition);
        }

        public function getHash(): string
        {
            return self::getSegmentHash($this->definition);
        }
    }

    final class Db
    {
        public static function query(string $sql): void
        {
            if (preg_match('/^SET SESSION wait_timeout = (\d+)$/', $sql, $found) !== 1) {
                throw new \LogicException("unknown statement: $sql");
            }
            \MatomoWorld::change(['wait_timeout' => (int) $found[1]]);
        }

        public static function getDbLock(string $name, int $tries): bool
        {
            return !in_array($name, \MatomoWorld::read()['locked'], true);
        }

        public static function fetchOne(string $sql, array $bind = []): mixed
        {
            if ($sql === 'SELECT 1') {
                \MatomoWorld::change(['pulses' => \MatomoWorld::read()['pulses'] + 1]);

                return 1;
            }
            [$column, $rows] = self::select($sql, $bind);
            if (preg_match('/^MIN\((\w+)\)$/', $column, $found) === 1) {
                return $rows === [] ? null : min(array_column($rows, $found[1]));
            }

            return $rows === [] ? false : ($rows[0][$column] ?? $column);
        }

        public static function fetchAll(string $sql, array $bind = []): array
        {
            return self::select($sql, $bind)[1];
        }

        private static function select(string $sql, array $bind): array
        {
            if (preg_match('/^SELECT (\S+) FROM `(\w+)` WHERE (.+?)(?: LIMIT 1)?$/', $sql, $part) !== 1) {
                throw new \LogicException("unknown statement: $sql");
            }
            $rows = \MatomoWorld::read()['tables'][$part[2]] ?? [];
            foreach (explode(' AND ', $part[3]) as $condition) {
                if (preg_match('/^(\w+) (=|<|>|>=) \?$/', $condition, $is) !== 1) {
                    throw new \LogicException("unknown condition: $condition");
                }
                $value = array_shift($bind);
                $rows = array_filter($rows, static fn (array $row): bool => match ($is[2]) {
                    '=' => $row[$is[1]] === $value,
                    '<' => $row[$is[1]] < $value,
                    '>' => $row[$is[1]] > $value,
                    '>=' => $row[$is[1]] >= $value,
                });
            }

            return [$part[1], array_values($rows)];
        }
    }

    final class Option
    {
        private static array $read = [];

        public static function get(string $name): string|false
        {
            return self::$read[$name] ??= \MatomoWorld::read()['options'][$name] ?? false;
        }

        public static function set(string $name, string $value): void
        {
            \MatomoWorld::change(['options' => [$name => $value]]);
            self::$read[$name] = $value;
        }

        public static function clearCachedOption(string $name): void
        {
            unset(self::$read[$name]);
        }

        public static function clearCache(): void
        {
            self::$read = [];
        }
    }

    final class Config
    {
        private array $sections;

        public function __construct(Application\Kernel\GlobalSettingsProvider $settings)
        {
            $this->sections = $settings->sections;
        }

        public static function getInstance(): self
        {
            return Container\StaticContainer::get(self::class);
        }

        public function __get(string $section): array
        {
            return $this->sections[$section];
        }

        public function __set(string $section, array $values): void
        {
            $this->sections[$section] = $values;
        }

        public function forceSave(): void
        {
            \MatomoWorld::write(['config' => $this->sections] + \MatomoWorld::read());
        }
    }
}

namespace Piwik\Application\Kernel {
    final class GlobalSettingsProvider
    {
        public array $sections;

        public function __construct()
        {
            $this->sections = \MatomoWorld::read()['config'];
        }
    }
}

namespace Piwik\Container {
    final class StaticContainer
    {
        private static array $held = [];

        public static function get(string $class): object
        {
            return self::$held[$class] ??= match ($class) {
                \Piwik\Config::class => new \Piwik\Config(new \Piwik\Application\Kernel\GlobalSettingsProvider()),
                \Piwik\Archive\ArchiveInvalidator::class => new \Piwik\Archive\ArchiveInvalidator(),
            };
        }

        public static function getContainer(): self
        {
            return new self();
        }

        public static function forget(): void
        {
            self::$held = [];
        }

        public function set(string $class, object $held): void
        {
            self::$held[$class] = $held;
        }
    }
}

namespace Piwik\Period {
    final class Factory
    {
        private const LOWER = ['week' => 'day', 'month' => 'week', 'year' => 'month'];

        public static function isPeriodEnabledForAPI(string $period): bool
        {
            return !in_array($period, \MatomoWorld::read()['periods_off'], true);
        }

        public static function isAnyLowerPeriodDisabledForAPI(string $period): bool
        {
            $lower = self::LOWER[$period] ?? null;

            return $lower !== null && (!self::isPeriodEnabledForAPI($lower) || self::isAnyLowerPeriodDisabledForAPI($lower));
        }
    }
}

namespace Piwik\ArchiveProcessor {
    use Piwik\Segment;

    final class Rules
    {
        public static function getSegmentsToProcess(array $sites): array
        {
            return \MatomoWorld::read()['segments'];
        }

        public static function getDoneFlagArchiveContainsAllPlugins(Segment $segment): string
        {
            return 'done' . $segment->getHash();
        }
    }
}

namespace Piwik\DataAccess {
    use Piwik\Date;

    final class ArchiveWriter
    {
        public const DONE_OK = 1;
    }

    final class ArchiveTableCreator
    {
        public static function getNumericTable(Date $date, bool $create = true): string
        {
            $table = 'matomo_archive_numeric_' . $date->toString('Y_m');

            return $create || isset(\MatomoWorld::read()['tables'][$table]) ? $table : '';
        }
    }
}

namespace Piwik\Archive {
    use Piwik\ArchiveProcessor\Rules;
    use Piwik\Piwik;
    use Piwik\Segment;

    use function Infinito\Matomo\Retention\bounds;

    final class ArchiveInvalidator
    {
        public function markArchivesAsInvalidated(
            array $sites,
            array $dates,
            string $period,
            ?Segment $segment = null,
            bool $cascadeDown = false,
            bool $forceRanges = false,
            ?string $name = null,
            bool $ignorePurgedDates = false
        ): void {
            $world = \MatomoWorld::read();
            foreach ($sites as $site) {
                foreach ($dates as $date) {
                    [$start, $end] = bounds($period, $date);
                    $world['tables']['matomo_archive_invalidations'][] = [
                        'idsite' => $site,
                        'name' => Rules::getDoneFlagArchiveContainsAllPlugins($segment ?? new Segment('', [$site])),
                        'period' => Piwik::$idPeriods[$period],
                        'date1' => $start,
                        'date2' => $end,
                    ];
                }
            }
            \MatomoWorld::write($world);
        }
    }
}

namespace Piwik\Plugins\SitesManager {
    final class API
    {
        public static function getInstance(): self
        {
            return new self();
        }

        public function getAllSitesId(): array
        {
            return array_keys(\MatomoWorld::read()['sites']);
        }
    }
}

namespace Piwik\Plugins\PrivacyManager {
    use Piwik\Config;
    use Piwik\Option;

    final class Controller
    {
        public static function isDataPurgeSettingsEnabled(): bool
        {
            return \MatomoWorld::read()['admin_may_save'];
        }
    }

    final class PrivacyManager
    {
        public static function getPurgeDataSettings(): array
        {
            $settings = array_map('intval', Config::getInstance()->Deletelogs);
            if (!Controller::isDataPurgeSettingsEnabled()) {
                return $settings;
            }
            foreach (array_keys($settings) as $name) {
                $saved = Option::get($name);
                $settings[$name] = $saved === false ? $settings[$name] : (int) $saved;
            }
            $settings['delete_logs_older_than'] = min($settings['delete_logs_older_than'], \MatomoWorld::read()['policy_days']);

            return $settings;
        }
    }
}
