<?php
/**
 * Give the MCP adapter a read-only Snipe-IT user and print its access token.
 *
 * Passport signs its tokens, so the deployment cannot pin one. What it pins is
 * the user and its permission group; the token is captured from the mint that
 * follows and handed to the adapter through its env file.
 *
 * Snipe-IT's image never provisions Passport's keys or its personal-access
 * client, so createToken() would throw on a fresh deployment. Both are ensured
 * here before anything is minted.
 *
 * Prints CHANGED or UNCHANGED on the first line and the token on the second.
 * Exits 1 when Snipe-IT's own API refuses the token it just minted.
 *
 * Environment:
 *     MCP_USER:          username to converge.
 *     MCP_PASSWORD:      password to pin on it.
 *     MCP_TOKEN_NAME:    personal access token name to converge.
 *     MCP_CURRENT_TOKEN: token the adapter holds today, or "" for none.
 *     MCP_API_HOST:      APP_URL host the loopback API probe sends as Host.
 */

// nocheck: mirrored-unit-test - boots Snipe-IT's Laravel kernel through
// bootstrap/app.php and mints through Passport against the live database; neither the
// autoloader nor the models exist outside the Snipe-IT image

require "vendor/autoload.php";
$app = require "bootstrap/app.php";
$app->make(Illuminate\Contracts\Console\Kernel::class)->bootstrap();

use Illuminate\Support\Facades\Artisan;
use Illuminate\Support\Facades\DB;

$username = getenv("MCP_USER");
$password = getenv("MCP_PASSWORD");
$tokenName = getenv("MCP_TOKEN_NAME");
$currentToken = trim((string) getenv("MCP_CURRENT_TOKEN"));
$apiHost = trim((string) getenv("MCP_API_HOST"));
if ($apiHost === "") {
    fwrite(STDERR, "MCP_API_HOST is not set\n");
    exit(1);
}

$permissions = json_encode([
    "self.api" => "1",
    "assets.view" => "1",
    "licenses.view" => "1",
]);

function apiStatus(string $token, string $host): int
{
    $probe = curl_init("http://127.0.0.1/api/v1/hardware?limit=1");
    curl_setopt_array($probe, [
        CURLOPT_RETURNTRANSFER => true,
        CURLOPT_HTTPHEADER => [
            "Host: " . $host,
            "Authorization: Bearer " . $token,
            "Accept: application/json",
        ],
        CURLOPT_TIMEOUT => 20,
    ]);
    curl_exec($probe);
    return (int) curl_getinfo($probe, CURLINFO_HTTP_CODE);
}

if ($currentToken !== "" && apiStatus($currentToken, $apiHost) === 200) {
    echo "UNCHANGED\n";
    echo $currentToken . "\n";
    exit(0);
}

$changed = false;

if (!file_exists(storage_path("oauth-private.key"))) {
    Artisan::call("passport:keys", ["--no-interaction" => true]);
    $changed = true;
}

$personalClients = Laravel\Passport\Passport::client()->newQuery()->where("revoked", false)->get();
if (!$personalClients->contains(fn ($client) => $client->hasGrantType("personal_access"))) {
    Artisan::call("passport:client", [
        "--personal" => true,
        "--name" => "Infinito personal access client",
        "--no-interaction" => true,
    ]);
    $changed = true;
}

$group = \App\Models\Group::where("name", "mcp-readonly")->first();
if (!$group) {
    $group = \App\Models\Group::create([
        "name" => "mcp-readonly",
        "permissions" => $permissions,
    ]);
    $changed = true;
} elseif ($group->permissions !== $permissions) {
    $group->permissions = $permissions;
    $group->save();
    $changed = true;
}

$user = \App\Models\User::where("username", $username)->whereNull("deleted_at")->first();
if (!$user) {
    $user = new \App\Models\User();
    $user->first_name = "MCP";
    $user->last_name = "Adapter";
    $user->username = $username;
    $user->activated = 1;
    $user->password = bcrypt($password);
    $user->save();
    $changed = true;
} elseif (!\Illuminate\Support\Facades\Hash::check($password, (string) $user->password)) {
    $user->password = bcrypt($password);
    $user->save();
    $changed = true;
}
$user->groups()->sync([$group->id]);

$revoked = DB::table("oauth_access_tokens")
    ->where("user_id", $user->id)
    ->where("name", $tokenName)
    ->where("revoked", 0)
    ->update(["revoked" => 1]);
$changed = $changed || $revoked > 0;

// TODO: mint without the "*" scope once a Snipe-IT release carries the fix for https://github.com/grokability/snipe-it/issues/20215
$token = $user->createToken($tokenName, ["*"])->accessToken;

$status = apiStatus($token, $apiHost);
if ($status !== 200) {
    fwrite(STDERR, "Snipe-IT's own API answered {$status} to the token it just minted\n");
    exit(1);
}

echo ($changed ? "CHANGED" : "UNCHANGED") . "\n";
echo $token . "\n";
