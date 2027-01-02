<?php

/**
 * MatomoFakeStore names a report "site period start": "made" are the reports that exist, "asked" the ones the program asks
 * for and "lost" the ones core:archive leaves out. "queue" holds how many reports of a site wait to be made again,
 * "broken" the error a method throws.
 */

declare(strict_types=1);

use Infinito\Matomo\Retention\Store;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\TestCase;

use function Infinito\Matomo\Retention\bounds;
use function Infinito\Matomo\Retention\missing;
use function Infinito\Matomo\Retention\run;

require_once dirname(__DIR__, 6) . '/roles/web-app-matomo/files/php/visit_retention.php';

final class MatomoFakeStore implements Store
{
    public const TODAY = '2026-12-29';

    private const GOOD = [0, "made 3 reports\nDone archiving!\n"];

    public array $section = ['delete_logs_enable' => 0, 'delete_logs_older_than' => 180];

    public array $saved = ['enabled' => null, 'days' => null];

    public array $made = [];

    public array $asked = [];

    public array $lost = [];

    public array $queue = [];

    public ?int $ordered = 90;

    public ?int $orderedDuringTheRun = null;

    public ?int $deployedAtTheArchive = null;

    public ?int $busy = null;

    public ?int $deployedAtTheWrite = null;

    public array $outcome = self::GOOD;

    public array $broken = [];

    public int $archived = 0;

    public int $writes = 0;

    public ?int $switchAtArchive = null;

    /**
     * @param array<int, string[]> $visits site to the days with visits
     */
    public function __construct(private array $visits = [1 => ['2026-03-04', '2026-12-28', self::TODAY]])
    {
    }

    public function sites(): array
    {
        return array_keys($this->visits);
    }

    public function periods(): array
    {
        return ['day', 'week', 'month', 'year'];
    }

    public function segments(int $site): array
    {
        return [''];
    }

    public function today(int $site): string
    {
        return self::TODAY;
    }

    public function nextVisitDay(int $site, ?string $from): ?string
    {
        foreach ($this->visits[$site] as $day) {
            if ($from === null || $day >= $from) {
                return $day;
            }
        }

        return null;
    }

    public function reported(int $site, string $segment, string $period, string $start, string $end): bool
    {
        $this->reach(__FUNCTION__);

        return in_array("$site $period $start", $this->made, true);
    }

    public function waiting(int $site, string $today): int
    {
        return $this->queue[$site] ?? 0;
    }

    public function request(int $site, string $segment, string $period, array $starts): void
    {
        foreach ($starts as $start) {
            $this->asked[] = "$site $period $start";
        }
    }

    public function order(int $days): bool
    {
        [$before, $this->ordered] = [$this->ordered, $days];

        return $before !== $days;
    }

    public function ordered(): ?int
    {
        return $this->ordered;
    }

    public function applied(): array
    {
        $this->reach(__FUNCTION__);

        return [
            'enabled' => $this->saved['enabled'] ?? (bool) $this->section['delete_logs_enable'],
            'days' => $this->saved['days'] ?? $this->section['delete_logs_older_than'],
            'every' => $this->section['delete_logs_schedule_lowest_interval'] ?? 1,
        ];
    }

    public function saved(): array
    {
        return $this->saved;
    }

    private function reach(string $method): void
    {
        if (isset($this->broken[$method])) {
            throw new RuntimeException($this->broken[$method]);
        }
    }

    public function write(array $values): bool
    {
        $this->reach(__FUNCTION__);
        if ($this->deployedAtTheWrite !== null) {
            [$days, $this->deployedAtTheWrite] = [$this->deployedAtTheWrite, null];
            run($this, 'days', (string) $days);
        }
        $before = $this->section;
        $this->section = array_merge($before, $values);
        $this->writes += (int) ($before !== $this->section);

        return $before !== $this->section;
    }

    public function lock(): ?int
    {
        return $this->busy;
    }

    public function archive(): array
    {
        $this->reach(__FUNCTION__);
        $this->archived++;
        $this->switchAtArchive = $this->section['delete_logs_enable'];
        $this->made = array_merge($this->made, array_diff($this->asked, $this->lost));
        $this->ordered = $this->orderedDuringTheRun ?? $this->ordered;
        if ($this->deployedAtTheArchive !== null) {
            run($this, 'days', (string) $this->deployedAtTheArchive);
        }

        return $this->outcome;
    }
}

final class VisitRetentionTest extends TestCase
{
    /**
     * @return array<string, mixed> the line the deploy reads
     */
    private static function deploy(Store $store, int $days): array
    {
        [$code, $line] = run($store, 'days', (string) $days);
        self::assertSame(0, $code, $line);

        return json_decode($line, true, 2, JSON_THROW_ON_ERROR);
    }

    public function testAGoodRunSwitchesTheDeletionOnWithTheNumber(): void
    {
        $store = new MatomoFakeStore();

        [$code, $line] = run($store, 'reports', '90');

        self::assertSame(0, $code, $line);
        self::assertStringStartsWith('[CHANGED] every report of the stored visits is made', $line);
        self::assertSame(['enabled' => true, 'days' => 90, 'every' => 1], $store->applied());
        self::assertSame(0, $store->switchAtArchive, 'the deletion was on before the reports were made');
    }

    public function testASecondGoodRunChangesNothing(): void
    {
        $store = new MatomoFakeStore();
        run($store, 'reports', '90');
        [$store->asked, $store->writes] = [[], 0];

        [$code, $line] = run($store, 'reports', '90');

        self::assertSame(0, $code, $line);
        self::assertStringStartsWith('[UNCHANGED]', $line);
        self::assertSame([[], 0, 2], [$store->asked, $store->writes, $store->archived]);
    }

    /**
     * @return iterable<string, array{0: array<string, mixed>, 1: int, 2: string}> what goes wrong, exit code and closing word
     */
    public static function unfinishedRuns(): iterable
    {
        yield 'core:archive fails' => [['outcome' => [1, "Done archiving!\n"]], 1, '[FAIL]'];
        yield 'core:archive leaves early without an error' => [['outcome' => [0, "Archiving is disabled\n"]], 1, '[FAIL]'];
        yield 'a report is still missing' => [['lost' => ['1 month 2026-03-01']], 1, '[FAIL]'];
        yield 'a report still has to be made again' => [['queue' => [1 => 2]], 1, '[FAIL]'];
        yield 'another run is at work' => [['busy' => 3600], 0, '[SKIPPED]'];
        yield 'the run of yesterday never ended' => [['busy' => 86400], 1, '[FAIL]'];
        yield 'a deploy asks for another number meanwhile' => [['orderedDuringTheRun' => 365], 0, '[SKIPPED]'];
        yield 'the last deploy asked for another number' => [['ordered' => 365], 1, '[FAIL]'];
        yield 'no deploy ever asked for a number' => [['ordered' => null], 1, '[FAIL]'];
    }

    #[DataProvider('unfinishedRuns')]
    public function testTheDeletionIsNeverSwitchedOnByARunThatDidNotEndWell(array $state, int $exit, string $word): void
    {
        $store = new MatomoFakeStore();
        foreach ($state as $name => $value) {
            $store->$name = $value;
        }

        [$code, $line] = run($store, 'reports', '90');

        self::assertSame($exit, $code, $line);
        self::assertStringStartsWith($word, $line);
        self::assertSame(['enabled' => false, 'days' => 180, 'every' => 1], $store->applied());
        self::assertSame(0, $store->writes);
    }

    #[DataProvider('unfinishedRuns')]
    public function testARunThatDidNotEndWellNeverLowersTheNumberOfARunningDeletion(array $state, int $exit, string $word): void
    {
        $store = new MatomoFakeStore();
        $store->section['delete_logs_enable'] = 1;
        foreach ($state as $name => $value) {
            $store->$name = $value;
        }

        run($store, 'reports', '90');

        self::assertSame(180, $store->applied()['days']);
    }

    /**
     * @return iterable<string, array{0: array<string, mixed>, 1: int, 2: string, 3: bool}> what goes wrong, days Matomo keeps, the day with a visit and whether the deletion stays on
     */
    public static function failedRunsWhileMatomoDeletes(): iterable
    {
        yield 'the run of yesterday never ended' => [['busy' => 86400], 180, '2026-07-03', false];
        yield 'the next run comes before the visit is old enough' => [['busy' => 86400], 180, '2026-07-04', true];
        yield 'the last deploy asked for another number' => [['ordered' => 365], 180, '2026-07-03', false];
        yield 'the report of the day cannot be made' => [['lost' => ['1 day 2026-07-03']], 180, '2026-07-03', false];
        yield 'only the report of the month is missing' => [['lost' => ['1 month 2026-07-01']], 180, '2026-07-03', true];
        yield 'core:archive does not start' => [['broken' => ['archive' => 'no process']], 180, '2026-07-03', false];
        yield 'nobody can tell whether a report exists' => [['broken' => ['reported' => 'no answer']], 180, '2026-07-04', false];
        yield 'the fewest days and a visit of yesterday' => [['busy' => 86400], 2, '2026-12-28', false];
    }

    #[DataProvider('failedRunsWhileMatomoDeletes')]
    public function testAFailedRunStopsTheDeletionBeforeAVisitGoesWithoutItsReport(array $state, int $days, string $day, bool $on): void
    {
        $store = new MatomoFakeStore([1 => [$day]]);
        $store->section = ['delete_logs_enable' => 1, 'delete_logs_older_than' => $days];
        foreach ($state as $name => $value) {
            $store->$name = $value;
        }

        [$code, $line] = run($store, 'reports', '90');

        self::assertSame(1, $code);
        self::assertStringStartsWith('[FAIL]', $line);
        self::assertSame(['enabled' => $on, 'days' => $days, 'every' => 1], $store->applied());
        self::assertSame(!$on, str_contains($line, 'Matomo deletes no visit until a run makes every report'));
    }

    public function testTheDeletionRestsWhileTheReportOfAnOldVisitIsMade(): void
    {
        foreach ([['2026-07-03', 0], ['2026-07-04', 1]] as [$day, $switch]) {
            $store = new MatomoFakeStore([1 => [$day]]);
            $store->section['delete_logs_enable'] = 1;

            [$code, $line] = run($store, 'reports', '90');

            self::assertSame([0, $switch], [$code, $store->switchAtArchive], $line);
            self::assertTrue($store->applied()['enabled']);
        }
    }

    public function testALowerNumberDeployedDuringTheRestWaitsForACompleteRun(): void
    {
        $store = new MatomoFakeStore([1 => ['2026-07-03']]);
        $store->section['delete_logs_enable'] = 1;
        [$store->deployedAtTheArchive, $store->lost] = [90, ['1 month 2026-07-01']];

        foreach ([1, 2] as $ignored) {
            [$code, $line] = run($store, 'reports', '90');

            self::assertSame([1, false], [$code, $store->applied()['enabled']]);
            self::assertStringContainsString('Matomo deletes no visit until a run makes every report', $line);
        }
    }

    public function testTheNextGoodRunSwitchesAStoppedDeletionOnAgain(): void
    {
        $store = new MatomoFakeStore();
        $store->section['delete_logs_enable'] = 1;
        $store->busy = 86400;
        run($store, 'reports', '90');
        self::assertFalse($store->applied()['enabled']);

        $store->busy = null;
        [$code, $line] = run($store, 'reports', '90');

        self::assertSame(0, $code, $line);
        self::assertSame(['enabled' => true, 'days' => 90, 'every' => 1], $store->applied());
    }

    public function testAFailedRunNamesTheSwitchOfAnAdministratorItCannotTurn(): void
    {
        $store = new MatomoFakeStore();
        $store->saved = ['enabled' => true, 'days' => 180];
        $store->busy = 86400;

        [$code, $line] = run($store, 'reports', '90');

        self::assertSame(1, $code);
        self::assertStringContainsString('an administrator switched the deletion on in Matomo', $line);
    }

    public function testAFailedRunNamesEveryCauseAndStopsTheDeletionWhereItCan(): void
    {
        foreach ([[['applied' => 'no database'], 0], [['write' => 'not writable'], 1]] as [$broken, $switch]) {
            $store = new MatomoFakeStore();
            [$store->section['delete_logs_enable'], $store->busy, $store->broken] = [1, 86400, $broken];

            [$code, $line] = run($store, 'reports', '90');

            self::assertSame([1, $switch], [$code, $store->section['delete_logs_enable']], $line);
            self::assertStringContainsString('began 24 hours ago', $line);
            self::assertStringContainsString(implode($broken), $line);
        }
    }

    public function testTheMissingReportIsNamed(): void
    {
        $store = new MatomoFakeStore();
        $store->lost = ['1 month 2026-03-01'];

        [, $line] = run($store, 'reports', '90');

        self::assertStringContainsString('site 1: 1 x month from 2026-03-01 on', $line);
    }

    public function testOnlyEndedPeriodsWithVisitsAndWithoutAReportAreAskedFor(): void
    {
        $store = new MatomoFakeStore([1 => ['2025-12-31', '2026-03-04', '2026-12-28', MatomoFakeStore::TODAY], 2 => []]);
        $store->made = ['1 week 2026-03-02', '1 month 2025-12-01'];

        self::assertSame(
            [
                [1, '', 'day', ['2025-12-31', '2026-03-04', '2026-12-28']],
                [1, '', 'week', ['2025-12-29']],
                [1, '', 'year', ['2025-01-01']],
                [1, '', 'month', ['2026-03-01']],
            ],
            missing($store)
        );
    }

    public function testASiteWithoutVisitsDoesNotHoldTheDeletionBack(): void
    {
        $store = new MatomoFakeStore([1 => []]);

        [$code, $line] = run($store, 'reports', '90');

        self::assertSame(0, $code, $line);
        self::assertTrue($store->applied()['enabled']);
    }

    /**
     * @return iterable<string, array{0: string, 1: string, 2: string, 3: string}> period, day, first and last day
     */
    public static function periodsAroundADay(): iterable
    {
        yield 'a day' => ['day', '2026-03-04', '2026-03-04', '2026-03-04'];
        yield 'a week begins on Monday' => ['week', '2026-03-08', '2026-03-02', '2026-03-08'];
        yield 'a week across two years' => ['week', '2027-01-01', '2026-12-28', '2027-01-03'];
        yield 'a leap month' => ['month', '2028-02-10', '2028-02-01', '2028-02-29'];
        yield 'a year' => ['year', '2026-07-01', '2026-01-01', '2026-12-31'];
    }

    #[DataProvider('periodsAroundADay')]
    public function testThePeriodAroundADay(string $period, string $day, string $start, string $end): void
    {
        self::assertSame([$start, $end], bounds($period, $day));
    }

    public function testTheDeployWritesTheNumberAndLeavesTheSwitchToTheTimer(): void
    {
        $store = new MatomoFakeStore();
        $store->ordered = null;

        self::assertSame(['changed' => true, 'days' => 90, 'every' => 1, 'pending' => true, 'refused' => false], self::deploy($store, 90));
        self::assertSame(90, $store->ordered);
        self::assertSame(['enabled' => false, 'days' => 90, 'every' => 1], $store->applied());
        self::assertSame(0, $store->archived);
        self::assertSame(['changed' => false, 'days' => 90, 'every' => 1, 'pending' => true, 'refused' => false], self::deploy($store, 90));
    }

    public function testTheDeployLeavesALowerNumberToTheTimerWhileMatomoDeletes(): void
    {
        $store = new MatomoFakeStore();
        self::deploy($store, 180);
        run($store, 'reports', '180');

        self::assertSame(['changed' => true, 'days' => 90, 'every' => 1, 'pending' => true, 'refused' => false], self::deploy($store, 90));
        self::assertSame(['enabled' => true, 'days' => 180, 'every' => 1], $store->applied());
        run($store, 'reports', '90');
        self::assertSame(['enabled' => true, 'days' => 90, 'every' => 1], $store->applied());
    }

    public function testTheDeployWritesAHigherNumberAtOnce(): void
    {
        $store = new MatomoFakeStore();
        self::deploy($store, 180);
        run($store, 'reports', '180');

        self::assertSame(['changed' => true, 'days' => 365, 'every' => 1, 'pending' => false, 'refused' => false], self::deploy($store, 365));
        self::assertSame(['enabled' => true, 'days' => 365, 'every' => 1], $store->applied());
    }

    public function testTheDeployLeavesAShorterPauseToTheTimerWhileMatomoDeletes(): void
    {
        $store = new MatomoFakeStore();
        $store->section = ['delete_logs_enable' => 1, 'delete_logs_older_than' => 180, 'delete_logs_schedule_lowest_interval' => 7];

        self::assertSame(['changed' => true, 'days' => 365, 'every' => 1, 'pending' => true, 'refused' => false], self::deploy($store, 365));
        self::assertSame(['enabled' => true, 'days' => 365, 'every' => 7], $store->applied());
        run($store, 'reports', '365');
        self::assertSame(['enabled' => true, 'days' => 365, 'every' => 1], $store->applied());
    }

    public function testAHigherNumberOfADeployWinsOverARunThatIsJustWritingItsOwn(): void
    {
        $store = new MatomoFakeStore();
        $store->deployedAtTheWrite = 365;

        [$code, $line] = run($store, 'reports', '90');

        self::assertSame(0, $code, $line);
        self::assertSame(['enabled' => true, 'days' => 365, 'every' => 1], $store->applied());
    }

    public function testALowerNumberOfADeployWaitsForTheNextRun(): void
    {
        $store = new MatomoFakeStore();
        $store->deployedAtTheWrite = 30;

        run($store, 'reports', '90');

        self::assertSame(['enabled' => true, 'days' => 90, 'every' => 1], $store->applied());
    }

    public function testTheDeployNamesTheNumberAnAdministratorSaved(): void
    {
        $store = new MatomoFakeStore();
        $store->saved = ['enabled' => true, 'days' => 365];

        $said = self::deploy($store, 90);

        self::assertSame([365, false, false], [$said['days'], $said['pending'], $said['refused']]);
    }

    public function testADeletionAnAdministratorSwitchedOffIsNamedAndStaysOff(): void
    {
        $store = new MatomoFakeStore();
        $store->saved = ['enabled' => false, 'days' => 365];

        $said = self::deploy($store, 90);
        [$code, $line] = run($store, 'reports', '90');

        self::assertSame([false, true], [$said['pending'], $said['refused']]);
        self::assertSame(0, $code, $line);
        self::assertStringStartsWith('[REFUSED]', $line);
        self::assertFalse($store->applied()['enabled']);
    }

    /**
     * @return iterable<string, array{0: string, 1: string}> mode and days
     */
    public static function unusableValues(): iterable
    {
        yield 'no days' => ['reports', ''];
        yield 'zero days' => ['reports', '0'];
        yield 'one day, which ends before the reports of a western time zone are made' => ['days', '1'];
        yield 'words' => ['days', 'soon'];
        yield 'half a day' => ['days', '1.5'];
        yield 'an unknown mode' => ['delete', '90'];
    }

    #[DataProvider('unusableValues')]
    public function testAnUnusableValueFailsBeforeAnyWrite(string $mode, string $days): void
    {
        $store = new MatomoFakeStore();

        [$code, $line] = run($store, $mode, $days);

        self::assertSame(1, $code);
        self::assertStringStartsWith('[FAIL]', $line);
        self::assertSame([0, 0], [$store->writes, $store->archived]);
    }
}
