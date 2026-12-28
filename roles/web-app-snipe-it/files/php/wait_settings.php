<?php
// nocheck: mirrored-unit-test - boots Snipe-IT's Laravel kernel through bootstrap/app.php; its exit code against a live install is the entire contract
/**
 * Exit: 0 when the settings row is stored, 1 when it is missing or the database refuses the query.
 */
require "vendor/autoload.php";
$app = require "bootstrap/app.php";
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();

try {
    $stored = Illuminate\Support\Facades\Schema::hasTable("settings")
        && \App\Models\Setting::query()->exists();
} catch (Illuminate\Database\QueryException $refused) {
    error_log($refused->getMessage());
    exit(1);
}
exit($stored ? 0 : 1);
