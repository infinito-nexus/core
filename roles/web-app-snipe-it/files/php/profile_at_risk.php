<?php
/**
 * Counts the accounts whose profile values the first directory mapping of a field can overwrite.
 *
 * Env:
 *   SNIPE_IT_SETTINGS           base64 JSON object of Setting column to the value the deploy writes
 *   SNIPE_IT_PROFILE_COLUMNS    base64 JSON object of Setting column to the User column it maps
 *   SNIPE_IT_PROFILE_PROTECTED  base64 JSON list of usernames the directory sync never reaches
 *
 * Output: JSON object of every Setting column that is stored empty, gets a value and has filled
 *         accounts, to the number of these accounts: deleted ones count, those of Snipe-IT's demo
 *         seeder do not.
 *
 * Exit: 0 with the object, non-zero with the name of the input that is no JSON list or object.
 */
$decoded = static function (string $name): array {
    $value = json_decode((string) base64_decode((string) getenv($name), true), true);
    if (!is_array($value)) {
        throw new InvalidArgumentException("$name is not a base64 JSON list or object");
    }
    return $value;
};

$wanted = $decoded('SNIPE_IT_SETTINGS');
$columns = $decoded('SNIPE_IT_PROFILE_COLUMNS');
$protected = $decoded('SNIPE_IT_PROFILE_PROTECTED');

require 'vendor/autoload.php';
$app = require 'bootstrap/app.php';
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();

$settings = \App\Models\Setting::getSettings();
$firstMapped = array_filter(
    $columns,
    static fn (string $setting): bool => (string) $settings->getRawOriginal($setting) === '' && (string) $wanted[$setting] !== '',
    ARRAY_FILTER_USE_KEY
);

$atRisk = [];
if ($firstMapped !== []) {
    foreach (\App\Models\User::withTrashed()->get() as $user) {
        if (in_array($user->username, $protected, true) || $user->getRawOriginal('notes') === 'Created by DB seeder') {
            continue;
        }
        foreach ($firstMapped as $setting => $column) {
            if ((string) $user->getRawOriginal($column) !== '') {
                $atRisk[$setting] = ($atRisk[$setting] ?? 0) + 1;
            }
        }
    }
}

echo json_encode((object) $atRisk, JSON_THROW_ON_ERROR);
