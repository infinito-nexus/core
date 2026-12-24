<?php

final class PinnedAppFetcher extends \OC\App\AppStore\Fetcher\AppFetcher
{
    private const RELEASE_FIELDS = ["version", "isNightly", "rawPlatformVersionSpec", "rawPhpVersionSpec", "download", "signature"];

    private string $appId;
    private string $pinned;
    private bool $fetched = false;

    public function pin(string $appId, string $pinned): self
    {
        $this->appId = $appId;
        $this->pinned = $pinned;
        $this->fileName = "apps-all-releases.json";
        return $this;
    }

    protected function fetch($ETag, $content, $allowUnstable = false): array
    {
        $this->fetched = true;
        $response = \OC\App\AppStore\Fetcher\Fetcher::fetch($ETag, $content, $allowUnstable);
        if (!is_array($response["data"] ?? null) || !array_is_list($response["data"])) {
            return [];
        }
        $fields = array_flip(self::RELEASE_FIELDS);
        $response["data"] = array_map(static fn (array $app): array => [
            "id" => $app["id"],
            "certificate" => $app["certificate"],
            "releases" => array_map(static fn (array $release): array => array_intersect_key($release, $fields), $app["releases"]),
        ], $response["data"]);
        return $response;
    }

    public function get($allowUnstable = false): array
    {
        $app = $this->pinnedApp($allowUnstable);
        if ($app === null && !$this->fetched) {
            $this->appData->getFolder("/")->getFile($this->fileName)->delete();
            $app = $this->pinnedApp($allowUnstable);
        }
        return [$app ?? throw new \RuntimeException("the app store lists no release {$this->pinned} of {$this->appId}")];
    }

    private function pinnedApp(bool $allowUnstable): ?array
    {
        $apps = parent::get($allowUnstable);
        if ($apps === []) {
            throw new \RuntimeException("the app store delivered no app list");
        }
        foreach ($apps as $app) {
            $release = $app["id"] === $this->appId ? $this->offered($app["releases"]) : null;
            if ($release !== null) {
                return [...$app, "releases" => [$release]];
            }
        }
        return null;
    }

    private function offered(array $releases): ?array
    {
        $newest = null;
        foreach (array_filter($releases, static fn (array $release): bool => !$release["isNightly"]) as $release) {
            if ($release["version"] === $this->pinned) {
                return $this->isSupported($release)
                    ? $release
                    : throw new \RuntimeException("{$this->appId} {$this->pinned} is not compatible with this version of the server");
            }
            if ($this->follows($release["version"], $newest["version"] ?? $this->pinned) && $this->isSupported($release)) {
                $newest = $release;
            }
        }
        return $newest;
    }

    private function follows(string $version, string $newest): bool
    {
        return !str_contains($version, "-")
            && explode(".", $version)[0] === explode(".", $this->pinned)[0]
            && version_compare($version, $newest, ">");
    }

    private function isSupported(array $release): bool
    {
        $parser = new \OC\App\AppStore\Version\VersionParser();
        $compare = new \OC\App\CompareVersion();
        foreach ([[$release["rawPlatformVersionSpec"], $this->getVersion()], [$release["rawPhpVersionSpec"], PHP_VERSION]] as [$spec, $running]) {
            $range = $parser->getVersion($spec);
            foreach ([[$range->getMinimumVersion(), ">="], [$range->getMaximumVersion(), "<="]] as [$bound, $operator]) {
                if ($bound !== "" && !$compare->isCompatible($running, $bound, $operator)) {
                    return false;
                }
            }
        }
        return true;
    }
}

function installPinnedApp(string $appId, string $pinned): int
{
    try {
        return convergePinnedApp($appId, $pinned);
    } catch (\Throwable $error) {
        echo "Error: " . $error->getMessage() . "\n";
        return 1;
    }
}

function convergePinnedApp(string $appId, string $pinned): int
{
    $apps = \OCP\Server::get(\OCP\App\IAppManager::class);
    $installed = $apps->getAppVersion($appId, false);
    if ($apps->isUpgradeRequired($appId)) {
        throw new \RuntimeException("the files of $appId are at $installed, but its migrations did not finish; run occ upgrade");
    }
    if ($installed === $pinned) {
        echo "$appId $installed already installed\n";
        return 0;
    }
    if ($installed !== "0" && version_compare($installed, $pinned, ">")) {
        echo "$appId $installed already installed, newer than the pinned $pinned\n";
        return 0;
    }

    $fetcher = \OCP\Server::get(PinnedAppFetcher::class)->pin($appId, $pinned);
    $release = $fetcher->get()[0]["releases"][0]["version"];
    if ($release !== $pinned) {
        echo "the app store dropped $appId $pinned, taking $release\n";
    }
    \OC::$server->registerService(\OC\App\AppStore\Fetcher\AppFetcher::class, static fn (): PinnedAppFetcher => $fetcher);

    $input = new \Symfony\Component\Console\Input\ArgvInput(["occ", $installed === "0" ? "app:install" : "app:update", $appId]);
    $application = \OCP\Server::get(\OC\Console\Application::class);
    $application->loadCommands($input, new \Symfony\Component\Console\Output\ConsoleOutput());
    $application->setAutoExit(false);
    $code = $application->run($input);

    $installed = $apps->getAppVersion($appId, false);
    if ($code === 0 && $installed !== $release) {
        throw new \RuntimeException("$appId is at $installed instead of $release");
    }
    return $code;
}
