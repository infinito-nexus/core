<?php

declare(strict_types=1);

use Infinito\Matomo\Retention\MatomoStore;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;
use Piwik\Config;
use Piwik\Container\StaticContainer;
use Piwik\Option;

use function Infinito\Matomo\Retention\missing;
use function Infinito\Matomo\Retention\run;

require_once __DIR__ . '/matomo/stubs.php';
require_once dirname(__DIR__, 6) . '/roles/web-app-matomo/files/php/visit_retention.php';

final class MatomoStoreTest extends TestCase
{
    private const NOW = '2026-12-29 12:00:00';

    private const SEGMENT = 'visitorType==new';

    private const VISIT = ['idsite' => 1, 'visit_last_action_time' => '2026-03-04 10:00:00'];

    private const MONTH = [
        'idsite' => 1,
        'name' => 'done',
        'period' => 3,
        'date1' => '2026-03-01',
        'date2' => '2026-03-31',
        'value' => 1,
        'ts_archived' => '2026-04-01 03:00:00',
    ];

    private string $file;

    protected function setUp(): void
    {
        $this->file = (string) tempnam(sys_get_temp_dir(), 'matomo');
        putenv("MATOMO_WORLD=$this->file");
        MatomoWorld::write([
            'config' => [
                'General' => ['trusted_hosts' => 'old.example'],
                'Deletelogs' => ['delete_logs_enable' => '0', 'delete_logs_older_than' => '180', 'delete_logs_schedule_lowest_interval' => '7'],
            ],
            'options' => ['infinito_visit_days' => '90'],
            'admin_may_save' => true,
            'policy_days' => 5000,
            'tables' => ['matomo_log_visit' => [self::VISIT], 'matomo_archive_invalidations' => []],
            'sites' => [1 => 'UTC'],
            'segments' => [self::SEGMENT],
            'unknown_segments' => [],
            'periods_off' => [],
            'locked' => [],
            'pulses' => 0,
            'archiver' => ['left_out' => [], 'meanwhile' => [], 'silent' => 0, 'says' => "Done archiving!\n", 'exit' => 0],
        ]);
        Option::clearCache();
        StaticContainer::forget();
        self::assertSame('old.example', Config::getInstance()->General['trusted_hosts'], 'Matomo reads its configuration when it starts');
    }

    protected function tearDown(): void
    {
        putenv('MATOMO_WORLD');
        unlink($this->file);
    }

    private static function store(int $pulse = 60, string $now = ''): MatomoStore
    {
        return new MatomoStore(__DIR__ . '/matomo/archiver.php', 'https://matomo.example', (int) strtotime(self::NOW . " UTC $now"), $pulse);
    }

    /**
     * @return array{0: int, 1: string} exit code and closing line of the timer
     */
    private function reports(string $days = '90', string $says = '//'): array
    {
        $this->expectOutputRegex($says);

        return run(self::store(), 'reports', $days);
    }

    private static function deletion(): array
    {
        return array_map('intval', MatomoWorld::read()['config']['Deletelogs']);
    }

    public function testAGoodRunMakesTheReportsOfEverySegmentAndSwitchesTheDeletionOn(): void
    {
        [$code, $line] = $this->reports();

        self::assertSame(0, $code, $line);
        self::assertStringStartsWith('[CHANGED]', $line);
        self::assertSame(['delete_logs_enable' => 1, 'delete_logs_older_than' => 90, 'delete_logs_schedule_lowest_interval' => 1], self::deletion());
        $made = array_column(MatomoWorld::read()['tables']['matomo_archive_numeric_2026_03'], 'name');
        self::assertSame(['done' => 3, 'done' . md5(self::SEGMENT) => 3], array_count_values($made), 'day, week and month of all visits and of the segment');
    }

    public function testAReportOfASegmentThatIsStillMissingKeepsTheDeletionOff(): void
    {
        MatomoWorld::change(['archiver' => ['left_out' => ['done' . md5(self::SEGMENT)]]]);

        [$code, $line] = $this->reports();

        self::assertSame(1, $code, $line);
        self::assertStringContainsString('segment ' . self::SEGMENT . ': 1 x month from 2026-03-01 on', $line);
        self::assertSame(0, self::deletion()['delete_logs_enable']);
    }

    public function testASegmentThatMatomoLeavesOutForASiteHoldsNothingBack(): void
    {
        MatomoWorld::change([
            'unknown_segments' => [self::SEGMENT],
            'archiver' => ['meanwhile' => ['tables' => ['matomo_archive_invalidations' => [['name' => 'done' . md5(self::SEGMENT)] + self::MONTH]]]],
        ]);

        [$code, $line] = $this->reports('90', '/^site 1 does not know the segment ' . self::SEGMENT . ',[^\n]+\n(?!.*does not know)/s');

        self::assertSame(0, $code, $line);
        self::assertSame(['done' => 3], array_count_values(array_column(MatomoWorld::read()['tables']['matomo_archive_numeric_2026_03'], 'name')));
        self::assertSame(1, self::deletion()['delete_logs_enable']);
    }

    public function testASettingSomebodyChangedDuringTheRunStays(): void
    {
        MatomoWorld::change(['archiver' => ['meanwhile' => ['config' => ['General' => ['trusted_hosts' => 'new.example']]]]]);

        [$code, $line] = $this->reports();

        self::assertSame(0, $code, $line);
        self::assertSame('new.example', MatomoWorld::read()['config']['General']['trusted_hosts']);
        self::assertSame(1, self::deletion()['delete_logs_enable']);
    }

    public function testARunLeavesTheNumberOfALaterDeployAlone(): void
    {
        MatomoWorld::change(['archiver' => ['meanwhile' => [
            'config' => ['Deletelogs' => ['delete_logs_older_than' => '365']],
            'options' => ['infinito_visit_days' => '365'],
        ]]]);

        [$code, $line] = $this->reports();

        self::assertSame(0, $code, $line);
        self::assertStringStartsWith('[SKIPPED]', $line);
        self::assertSame([0, 365], [self::deletion()['delete_logs_enable'], self::deletion()['delete_logs_older_than']]);
    }

    public function testADeletionAnAdministratorSwitchesOffDuringTheRunIsNamed(): void
    {
        self::assertFalse(Option::get('delete_logs_enable'), 'Matomo itself read the option before the run');
        MatomoWorld::change(['archiver' => ['meanwhile' => ['options' => ['delete_logs_enable' => '0']]]]);

        [$code, $line] = $this->reports();

        self::assertSame(0, $code, $line);
        self::assertStringStartsWith('[REFUSED]', $line);
    }

    public function testATimerWithoutADeployBehindItStartsNothing(): void
    {
        foreach (['another number' => ['infinito_visit_days' => '365'], 'no number' => []] as $case => $options) {
            MatomoWorld::write(['options' => $options] + MatomoWorld::read());

            [$code, $line] = run(self::store(), 'reports', '90');

            self::assertSame(1, $code, "$case: $line");
            self::assertArrayNotHasKey('matomo_archive_numeric_2026_03', MatomoWorld::read()['tables'], $case);
            self::assertSame(0, self::deletion()['delete_logs_enable'], $case);
        }
    }

    public function testTheLockOfAnotherRunIsRespected(): void
    {
        self::assertNull(self::store()->lock());
        MatomoWorld::change(['locked' => ['infinito_visit_retention']]);

        [$code, $line] = run(self::store(), 'reports', '90');

        self::assertSame(0, $code, $line);
        self::assertStringStartsWith('[SKIPPED]', $line);
        [$code, $line] = run(self::store(now: '+1 day'), 'reports', '90');
        self::assertSame(1, $code, $line);
        self::assertStringContainsString('24 hours', $line);
    }

    public function testTheConnectionThatHoldsTheLockStaysInUseWhileTheArchiverIsSilent(): void
    {
        MatomoWorld::change(['archiver' => ['silent' => 3]]);
        $this->expectOutputString("Done archiving!\n");

        self::assertSame([0, "Done archiving!\n"], self::store(1)->archive());
        self::assertGreaterThanOrEqual(2, MatomoWorld::read()['pulses']);
    }

    public function testTheExitCodeOfTheArchiverCounts(): void
    {
        MatomoWorld::change(['archiver' => ['exit' => 3]]);

        [$code, $line] = $this->reports();

        self::assertSame([1, '[FAIL] core:archive ended with 3; Matomo deletes no visit until a run makes every report'], [$code, $line]);
    }

    /**
     * @return iterable<string, array{0: array<string, mixed>}> what makes a stored report of the month useless
     */
    public static function uselessReports(): iterable
    {
        yield 'of another site' => [['idsite' => 2]];
        yield 'of another period' => [['period' => 2]];
        yield 'of another month' => [['date1' => '2026-03-02']];
        yield 'of a longer time' => [['date2' => '2026-04-01']];
        yield 'of a segment' => [['name' => 'done' . '0123456789abcdef0123456789abcdef']];
        yield 'of one plugin' => [['name' => 'done.Actions']];
        yield 'that is outdated' => [['value' => 4]];
        yield 'from before the month ended' => [['ts_archived' => '2026-03-31 23:59:59']];
    }

    #[DataProvider('uselessReports')]
    public function testOnlyAFinishedReportOfTheWholePeriodCounts(array $fault): void
    {
        $put = static fn (array $row) => MatomoWorld::change(['tables' => ['matomo_archive_numeric_2026_03' => [$row]]]);
        $asked = [1, '', 'month', '2026-03-01', '2026-03-31'];

        self::assertFalse(self::store()->reported(...$asked), 'without any report');
        $put($fault + self::MONTH);
        self::assertFalse(self::store()->reported(...$asked));
        $put(self::MONTH);
        self::assertTrue(self::store()->reported(...$asked));
    }

    public function testADayIsTheDayOfTheWebsite(): void
    {
        MatomoWorld::change([
            'sites' => [1 => 'Pacific/Auckland'],
            'segments' => [],
            'tables' => ['matomo_log_visit' => [
                ['idsite' => 1, 'visit_last_action_time' => '2026-12-24 10:59:59'],
                ['idsite' => 1, 'visit_last_action_time' => '2026-12-28 11:00:00'],
                ['idsite' => 2, 'visit_last_action_time' => '2026-01-01 00:00:00'],
            ]],
        ]);

        self::assertSame('2026-12-30', self::store()->today(1));
        self::assertSame('2026-12-24', self::store()->nextVisitDay(1, null));
        self::assertSame('2026-12-24', self::store()->nextVisitDay(1, '2026-12-24'));
        self::assertSame('2026-12-29', self::store()->nextVisitDay(1, '2026-12-25'));
        self::assertNull(self::store()->nextVisitDay(1, '2026-12-30'));
    }

    public function testOnlyPeriodsMatomoMakesReportsForAreAskedFor(): void
    {
        self::assertSame(['day', 'week', 'month', 'year'], self::store()->periods());
        MatomoWorld::change(['periods_off' => ['week']]);
        self::assertSame(['day'], self::store()->periods());
        self::assertSame(['day'], array_unique(array_column(missing(self::store()), 2)));
    }

    public function testAReportInTheQueueWaitsUnlessItsSegmentIsGoneOrItsPeriodRuns(): void
    {
        $row = static fn (string $name, string $end, int $site = 1): array => ['idsite' => $site, 'name' => $name, 'date2' => $end];
        MatomoWorld::change(['tables' => ['matomo_archive_invalidations' => [
            $row('done', '2026-12-28'),
            $row('done' . md5(self::SEGMENT), '2026-12-28'),
            $row('done.Actions', '2026-12-28'),
            $row('done' . md5('gone==1'), '2026-12-28'),
            $row('done' . md5('gone==1') . '.Actions', '2026-12-28'),
            $row('done', '2026-12-29'),
            $row('done', '2026-12-28', 2),
        ]]]);

        self::assertSame(3, self::store()->waiting(1, '2026-12-29'));
    }

    public function testTheDeployNamesWhatAppliesInMatomo(): void
    {
        $say = static fn (string $days): array => json_decode(run(self::store(), 'days', $days)[1], true, 2, JSON_THROW_ON_ERROR);
        $said = ['changed' => true, 'days' => 100, 'every' => 1, 'pending' => true, 'refused' => false];

        self::assertSame($said, $say('100'));
        self::assertSame(['changed' => false] + $said, $say('100'));
        MatomoWorld::change(['policy_days' => 759]);
        self::assertSame(759, $say('1000')['days']);
        MatomoWorld::change(['options' => ['delete_logs_enable' => '1', 'delete_logs_older_than' => '365', 'delete_logs_schedule_lowest_interval' => '30']]);
        Option::clearCache();
        self::assertSame(['changed' => true, 'days' => 365, 'every' => 30, 'pending' => false, 'refused' => false], $say('100'));
        MatomoWorld::change(['admin_may_save' => false, 'options' => ['delete_logs_enable' => '0']]);
        Option::clearCache();
        self::assertSame(['changed' => false] + $said, $say('100'), 'Matomo ignores what an administrator saved');
    }
}
