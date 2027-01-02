<?php

declare(strict_types=1);

namespace Infinito\Matomo\Retention;

use DateTimeImmutable;
use Piwik\Access;
use Piwik\Application\Environment;
use Piwik\Application\Kernel\GlobalSettingsProvider;
use Piwik\Archive\ArchiveInvalidator;
use Piwik\ArchiveProcessor\Rules;
use Piwik\Common;
use Piwik\Config;
use Piwik\Container\StaticContainer;
use Piwik\DataAccess\ArchiveTableCreator;
use Piwik\DataAccess\ArchiveWriter;
use Piwik\Date;
use Piwik\Db;
use Piwik\FrontController;
use Piwik\Option;
use Piwik\Period\Factory;
use Piwik\Piwik;
use Piwik\Plugins\PrivacyManager\Controller;
use Piwik\Plugins\PrivacyManager\PrivacyManager;
use Piwik\Plugins\SitesManager\API as Sites;
use Piwik\Segment;
use Piwik\Site;
use RuntimeException;
use Throwable;

const FEWEST_DAYS = 2;
const LONGEST_RUN_SECONDS = 43200;

/**
 * Env:
 *   MATOMO_CONSOLE         path of Matomo's console, whose folder holds the installation
 *   MATOMO_SITE_URL        address Matomo answers on, for core:archive
 *   MATOMO_VISIT_DAYS      days Matomo keeps a single visit, 2 or more
 *   MATOMO_RETENTION_MODE  "days" is the deploy: it records the number as the ordered one and writes it, never
 *                          switches the deletion on and leaves a lower number and a shorter pause between two
 *                          deletions to "reports" while Matomo deletes already;
 *                          "reports" is the timer: it makes every missing report, then writes the number and
 *                          switches the deletion on, as long as no deploy ordered another number
 *
 * Output: in days mode {"changed": bool, "days": int, "every": int, "pending": bool, "refused": bool}, where days is
 *   the number that applies, one an admin saved or a privacy policy of Matomo caps included, every the days between
 *   two deletions, pending tells that the next good run in reports mode lets Matomo delete visits it keeps now, and
 *   refused that an admin switched the deletion off;
 *   in reports mode each segment a website does not know, what core:archive prints, then [CHANGED], [UNCHANGED], [REFUSED] or [SKIPPED].
 * Exit: 1 with [FAIL] on stderr unless every report is there; the deletion then stops before it takes a visit whose day lacks its report.
 */
interface Store
{
    /** @return int[] */
    public function sites(): array;

    /** @return string[] the periods Matomo makes reports for, out of day, week, month and year */
    public function periods(): array;

    /** @return string[] the segments Matomo makes reports for in advance, the empty one for all visits first; one the site does not know is left out, as core:archive does */
    public function segments(int $site): array;

    /** @return string today in the time zone of the site, Y-m-d */
    public function today(int $site): string;

    /** @return string|null the first day with a visit from the given day on, or of all when it is null */
    public function nextVisitDay(int $site, ?string $from): ?string;

    /** @return bool whether a complete report exists that was made after the period had ended */
    public function reported(int $site, string $segment, string $period, string $start, string $end): bool;

    /** @return int reports of periods that ended before the given day and that core:archive still has to make again */
    public function waiting(int $site, string $today): int;

    /** @param string[] $starts first days of the periods whose report has to be made */
    public function request(int $site, string $segment, string $period, array $starts): void;

    /** @return bool whether the number of days the deploy asks for changed */
    public function order(int $days): bool;

    /** @return int|null the number of days the last deploy asked for, also when it ran after this program started */
    public function ordered(): ?int;

    /** @return array{enabled: bool, days: int, every: int} what Matomo applies, every being the days between two deletions */
    public function applied(): array;

    /** @return array{enabled: ?bool, days: ?int} what an admin saved in the application, which wins over the configuration; null without such a value */
    public function saved(): array;

    /** @param array<string, int> $values keys of the section Deletelogs; what others changed meanwhile stays, and the answer is whether a value changed */
    public function write(array $values): bool;

    /** @return int|null null when this run got the lock, else the seconds since the run that holds it began */
    public function lock(): ?int;

    /** @return array{0: int, 1: string} exit code and output of core:archive */
    public function archive(): array;
}

final class MatomoStore implements Store
{
    private const LOCK = 'infinito_visit_retention';
    private const LOST_AFTER_SECONDS = 600;
    private const ORDER = 'infinito_visit_days';
    private const BEGUN = 'infinito_visit_reports_begun';
    private array $told = [];

    /** @param int $pulse longest pause in seconds between two queries while core:archive runs, so that no proxy drops the connection that holds the lock */
    public function __construct(private string $console, private string $url, private int $now, private int $pulse = 60)
    {
    }

    public function sites(): array
    {
        return array_map('intval', Sites::getInstance()->getAllSitesId());
    }

    public function periods(): array
    {
        return array_values(array_filter(array_keys(Piwik::$idPeriods), static fn (string $period): bool => $period !== 'range' && Factory::isPeriodEnabledForAPI($period) && !Factory::isAnyLowerPeriodDisabledForAPI($period)));
    }

    public function segments(int $site): array
    {
        $segments = Rules::getSegmentsToProcess([$site]);
        $known = array_filter($segments, static fn (string $segment): bool => Segment::isAvailable($segment, [$site]));
        foreach (array_diff($segments, $known, $this->told[$site] ?? []) as $unknown) {
            $this->told[$site][] = $unknown;
            echo "site $site does not know the segment $unknown, Matomo makes no report for it\n";
        }

        return ['', ...array_values($known)];
    }

    public function today(int $site): string
    {
        return $this->day($site, $this->now);
    }

    public function nextVisitDay(int $site, ?string $from): ?string
    {
        $start = $from === null ? '1970-01-01 00:00:00' : $this->moment($site, $from)->getDateStartUTC();
        $found = Db::fetchOne('SELECT MIN(visit_last_action_time) FROM `' . Common::prefixTable('log_visit') . '` WHERE idsite = ? AND visit_last_action_time >= ?', [$site, $start]);

        return $found ? $this->day($site, $found) : null;
    }

    public function reported(int $site, string $segment, string $period, string $start, string $end): bool
    {
        $table = ArchiveTableCreator::getNumericTable(Date::factory($start), false);
        $flag = Rules::getDoneFlagArchiveContainsAllPlugins(new Segment($segment, [$site]));

        return $table && Db::fetchOne(
            "SELECT 1 FROM `$table` WHERE idsite = ? AND period = ? AND date1 = ? AND date2 = ? AND name = ? AND value = ? AND ts_archived > ? LIMIT 1",
            [$site, Piwik::$idPeriods[$period], $start, $end, $flag, ArchiveWriter::DONE_OK, $this->moment($site, $end)->getDateEndUTC()]
        );
    }

    public function waiting(int $site, string $today): int
    {
        $kept = array_map(static fn (string $segment): string => Segment::getSegmentHash($segment), $this->segments($site));
        $names = Db::fetchAll('SELECT name FROM `' . Common::prefixTable('archive_invalidations') . '` WHERE idsite = ? AND date2 < ?', [$site, $today]);
        $counts = static fn (string $name): bool => preg_match('/^done([0-9a-f]{32})/', $name, $segment) !== 1 || in_array($segment[1], $kept, true);

        return count(array_filter(array_column($names, 'name'), $counts));
    }

    public function request(int $site, string $segment, string $period, array $starts): void
    {
        StaticContainer::get(ArchiveInvalidator::class)->markArchivesAsInvalidated([$site], $starts, $period, new Segment($segment, [$site]), false, false, null, true);
    }

    public function order(int $days): bool
    {
        $changed = $this->ordered() !== $days;
        Option::set(self::ORDER, (string) $days);

        return $changed;
    }

    public function ordered(): ?int
    {
        Option::clearCachedOption(self::ORDER);
        $days = Option::get(self::ORDER);

        return $days === false ? null : (int) $days;
    }

    public function applied(): array
    {
        $settings = PrivacyManager::getPurgeDataSettings();

        return ['enabled' => (bool) $settings['delete_logs_enable'], 'days' => (int) $settings['delete_logs_older_than'], 'every' => (int) $settings['delete_logs_schedule_lowest_interval']];
    }

    public function saved(): array
    {
        [$enabled, $days] = array_map(static fn (string $name): string|false => Controller::isDataPurgeSettingsEnabled() ? Option::get($name) : false, ['delete_logs_enable', 'delete_logs_older_than']);

        return ['enabled' => $enabled === false ? null : (bool) $enabled, 'days' => $days === false ? null : (int) $days];
    }

    public function write(array $values): bool
    {
        Option::clearCache();
        $config = new Config(new GlobalSettingsProvider());
        StaticContainer::getContainer()->set(Config::class, $config);
        $section = $config->Deletelogs;
        if (array_map('intval', array_intersect_key($section, $values)) == $values) {
            return false;
        }
        $config->Deletelogs = array_merge($section, $values);
        $config->forceSave();

        return true;
    }

    public function lock(): ?int
    {
        Db::query('SET SESSION wait_timeout = ' . self::LOST_AFTER_SECONDS);
        if (Db::getDbLock(self::LOCK, 1)) {
            Option::set(self::BEGUN, (string) $this->now);

            return null;
        }
        Option::clearCachedOption(self::BEGUN);

        return $this->now - (int) Option::get(self::BEGUN);
    }

    public function archive(): array
    {
        $process = proc_open(
            [PHP_BINARY, $this->console, 'core:archive', '--no-ansi', '--url=' . $this->url],
            [0 => ['file', '/dev/null', 'r'], 1 => ['pipe', 'w'], 2 => ['redirect', 1]],
            $pipes
        );
        if ($process === false) {
            throw new RuntimeException('core:archive did not start');
        }
        stream_set_blocking($pipes[1], false);
        $output = '';
        while (!feof($pipes[1])) {
            [$ready, $write, $except] = [[$pipes[1]], null, null];
            stream_select($ready, $write, $except, $this->pulse);
            $part = (string) fread($pipes[1], 8192);
            $output .= $part;
            echo $part;
            Db::fetchOne('SELECT 1');
        }
        fclose($pipes[1]);

        return [proc_close($process), $output];
    }

    private function day(int $site, int|string $moment): string
    {
        return Date::factory($moment, Site::getTimezoneFor($site))->toString();
    }

    private function moment(int $site, string $day): Date
    {
        return Date::factory($day)->setTimezone(Site::getTimezoneFor($site));
    }
}

/**
 * @param string $period day, week, month or year
 * @return array{0: string, 1: string} first and last day of the period around the day
 */
function bounds(string $period, string $day): array
{
    $date = new DateTimeImmutable($day);
    [$start, $end] = match ($period) {
        'day' => [$date, $date],
        'week' => [$date->modify('monday this week'), $date->modify('sunday this week')],
        'month' => [$date->modify('first day of this month'), $date->modify('last day of this month')],
        'year' => [$date->modify('first day of january'), $date->modify('last day of december')],
    };

    return [$start->format('Y-m-d'), $end->format('Y-m-d')];
}

/**
 * @return list<array{0: int, 1: string, 2: string, 3: string[]}> site, segment, period and the first days of the periods that have ended, hold visits and lack their report
 */
function missing(Store $store): array
{
    $missing = [];
    $periods = $store->periods();
    foreach ($store->sites() as $site) {
        $today = $store->today($site);
        $segments = $store->segments($site);
        $seen = [];
        $day = $store->nextVisitDay($site, null);
        while ($day !== null && $day < $today) {
            foreach ($periods as $period) {
                [$start, $end] = bounds($period, $day);
                if ($end >= $today || isset($seen[$period][$start])) {
                    continue;
                }
                $seen[$period][$start] = true;
                foreach ($segments as $segment) {
                    if (!$store->reported($site, $segment, $period, $start, $end)) {
                        $missing["$site $period $segment"] ??= [$site, $segment, $period, []];
                        $missing["$site $period $segment"][3][] = $start;
                    }
                }
            }
            $day = $store->nextVisitDay($site, (new DateTimeImmutable($day))->modify('+1 day')->format('Y-m-d'));
        }
    }

    return array_values($missing);
}

/**
 * @param list<array{0: int, 1: string, 2: string, 3: string[]}> $missing what missing() returned
 * @return string the periods in words, the first of each kind named
 */
function named(array $missing): string
{
    $name = static fn (int $site, string $segment, string $period, array $starts): string => sprintf('site %d%s: %d x %s from %s on', $site, $segment === '' ? '' : ", segment $segment", count($starts), $period, $starts[0]);

    return implode(', ', array_map(static fn (array $one): string => $name(...$one), $missing));
}

/** @return string|null what is left after every missing report was asked for, null when all reports are there */
function gap(Store $store): ?string
{
    foreach (missing($store) as [$site, $segment, $period, $starts]) {
        $store->request($site, $segment, $period, $starts);
    }
    [$code, $output] = $store->archive();
    if ($code !== 0) {
        return "core:archive ended with $code";
    }
    if (!str_contains($output, 'Done archiving!')) {
        return 'core:archive ended before it made the reports';
    }
    $missing = missing($store);
    if ($missing !== []) {
        return 'reports are still missing, ' . named($missing);
    }
    foreach ($store->sites() as $site) {
        $waiting = $store->waiting($site, $store->today($site));
        if ($waiting > 0) {
            return "$waiting reports of site $site still wait to be made again";
        }
    }

    return null;
}

/** @return array{0: int, 1: string} exit code and the closing line */
function reports(Store $store, int $days): array
{
    $busy = $store->lock();
    if ($busy !== null) {
        return $busy < LONGEST_RUN_SECONDS
            ? [0, '[SKIPPED] another run makes the reports']
            : [1, sprintf('[FAIL] the run that holds the lock began %d hours ago; when it hangs, restart the container of Matomo', intdiv($busy, 3600))];
    }
    if ($store->ordered() !== $days) {
        return [1, "[FAIL] this timer keeps visits $days days, the last deploy asked for another number; deploy again"];
    }
    $before = $store->applied();
    $rests = $before['enabled'] && endangered($store) && $store->write(['delete_logs_enable' => 0]);
    try {
        $gap = gap($store);
    } finally {
        if ($rests && $store->applied()['days'] >= $before['days'] && !endangered($store)) {
            $store->write(['delete_logs_enable' => 1]);
        }
    }
    if ($gap !== null) {
        return [1, "[FAIL] $gap"];
    }
    if ($store->ordered() !== $days) {
        return [0, '[SKIPPED] a deploy asked for another number of days meanwhile, the next run goes on with it'];
    }
    $state = $store->write(settings($days) + ['delete_logs_enable' => 1]) ? 'CHANGED' : 'UNCHANGED';
    $store->write(settings(max($days, $store->ordered())));
    if ($store->saved()['enabled'] === false) {
        return [0, '[REFUSED] every report of the stored visits is made, but an administrator switched the deletion off in Matomo'];
    }

    return [0, "[$state] every report of the stored visits is made, Matomo deletes visits older than {$store->applied()['days']} days"];
}

/** @return bool whether a deletion that is on takes a visit before the next run although the report of its day is missing */
function endangered(Store $store): bool
{
    $applied = $store->applied();
    foreach (missing($store) as [$site, , $period, $starts]) {
        $spared = (new DateTimeImmutable($store->today($site)))->modify(FEWEST_DAYS - $applied['days'] . ' days')->format('Y-m-d');
        if ($period === 'day' && $starts[0] < $spared) {
            return true;
        }
    }

    return false;
}

/** @return array{0: int, 1: string} what reports() answers, after the deletion stopped when its failure endangers a visit or nobody can tell */
function guarded(Store $store, int $days): array
{
    try {
        [$code, $line] = reports($store, $days);
    } catch (Throwable $error) {
        [$code, $line] = [1, '[FAIL] ' . $error->getMessage()];
    }
    try {
        if ($code === 0 || (!endangered($store) && $store->applied()['enabled'])) {
            return [$code, $line];
        }
    } catch (Throwable $error) {
        $line .= "; the missing reports cannot be looked up: {$error->getMessage()}";
    }
    try {
        $store->write(['delete_logs_enable' => 0]);

        return [$code, $line . ($store->applied()['enabled']
            ? '; visits without a report are deleted next, because an administrator switched the deletion on in Matomo: switch it off there'
            : '; Matomo deletes no visit until a run makes every report')];
    } catch (Throwable $error) {
        return [$code, "$line; check in Matomo that the deletion is off: {$error->getMessage()}"];
    }
}

/** @return array{0: int, 1: string} exit code and the JSON line */
function days(Store $store, int $days): array
{
    $applied = $store->applied();
    $saved = $store->saved();
    $refused = $saved['enabled'] === false;
    $deletes = $applied['enabled'] && $saved['days'] === null;
    $lower = $deletes && $days < $applied['days'];
    $sooner = $deletes && $applied['every'] > 1;
    $left = array_filter(['delete_logs_older_than' => $lower, 'delete_logs_schedule_lowest_interval' => $sooner]);
    $ordered = $store->order($days);
    $written = $store->write(array_diff_key(settings($days), $left));
    $then = array_merge($store->applied(), $lower ? ['days' => $days] : [], $sooner ? ['every' => 1] : []);

    return [0, json_encode([
        'changed' => $ordered || $written,
        'days' => $then['days'],
        'every' => $then['every'],
        'pending' => !$refused && (!$applied['enabled'] || $left !== []),
        'refused' => $refused,
    ], JSON_THROW_ON_ERROR)];
}

/** @return array<string, int> the number and the shortest pause between two deletions, one day */
function settings(int $days): array
{
    return ['delete_logs_older_than' => $days, 'delete_logs_schedule_lowest_interval' => 1];
}

/** @return array{0: int, 1: string} exit code and the closing line */
function run(Store $store, string $mode, string $days): array
{
    if (preg_match('/^[1-9][0-9]*$/', $days) !== 1 || (int) $days < FEWEST_DAYS) {
        return [1, sprintf("[FAIL] MATOMO_VISIT_DAYS must be a whole number of days from %d on, not '%s'", FEWEST_DAYS, $days)];
    }

    return match ($mode) {
        'days' => days($store, (int) $days),
        'reports' => guarded($store, (int) $days),
        default => [1, "[FAIL] MATOMO_RETENTION_MODE must be days or reports, not '$mode'"],
    };
}

function required(string $name): string
{
    $value = getenv($name);
    if ($value === false || $value === '') {
        throw new RuntimeException("$name is empty");
    }

    return $value;
}

function main(): int
{
    try {
        [$console, $url, $mode, $days] = array_map(required(...), ['MATOMO_CONSOLE', 'MATOMO_SITE_URL', 'MATOMO_RETENTION_MODE', 'MATOMO_VISIT_DAYS']);

        define('PIWIK_INCLUDE_PATH', dirname($console));
        define('PIWIK_USER_PATH', PIWIK_INCLUDE_PATH);
        define('PIWIK_ENABLE_DISPATCH', false);
        define('PIWIK_ENABLE_ERROR_HANDLER', false);
        define('PIWIK_ENABLE_SESSION_START', false);
        require_once PIWIK_INCLUDE_PATH . '/index.php';
        (new Environment(null))->init();
        FrontController::getInstance()->init();

        [$code, $line] = Access::doAsSuperUser(static fn (): array => run(new MatomoStore($console, $url, time()), $mode, $days));
    } catch (Throwable $error) {
        [$code, $line] = [1, '[FAIL] ' . $error->getMessage()];
    }

    file_put_contents($code === 0 ? 'php://stdout' : 'php://stderr', $line . "\n");

    return $code;
}

if (!debug_backtrace()) {
    exit(main());
}
