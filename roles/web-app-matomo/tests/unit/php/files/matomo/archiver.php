<?php

/**
 * Stands in for Matomo's console: makes every report the queue asks for.
 *
 * Args: core:archive and its options.
 * Key "archiver" of the installation:
 *   left_out   names of done flags whose reports are dropped instead of made
 *   meanwhile  what others change in the installation during the run
 *   silent     seconds without a line
 *   says       what it prints at the end
 *   exit       its exit code
 */

declare(strict_types=1);

require_once __DIR__ . '/stubs.php';

if ($argv[1] !== 'core:archive') {
    exit(64);
}
$world = MatomoWorld::read();
['left_out' => $leftOut, 'meanwhile' => $meanwhile, 'silent' => $silent, 'says' => $says, 'exit' => $exit] = $world['archiver'];
foreach ($world['tables']['matomo_archive_invalidations'] as $asked) {
    if (!in_array($asked['name'], $leftOut, true)) {
        $table = 'matomo_archive_numeric_' . date_create($asked['date1'])->format('Y_m');
        $world['tables'][$table][] = $asked + ['value' => 1, 'ts_archived' => gmdate('Y-m-d H:i:s')];
    }
}
$world['tables']['matomo_archive_invalidations'] = [];
MatomoWorld::write(array_replace_recursive($world, $meanwhile));
sleep($silent);
echo $says;
exit($exit);
