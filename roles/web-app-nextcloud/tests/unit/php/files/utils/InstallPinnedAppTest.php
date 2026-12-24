<?php

declare(strict_types=1);

namespace OC\App {
    final class CompareVersion
    {
        public function isCompatible(string $actual, string $required, string $comparator): bool
        {
            return version_compare(explode('.', $actual)[0], explode('.', $required)[0], $comparator);
        }
    }
}

namespace OC\App\AppStore\Version {
    final class Version
    {
        public function __construct(private string $minimum, private string $maximum)
        {
        }

        public function getMinimumVersion(): string
        {
            return $this->minimum;
        }

        public function getMaximumVersion(): string
        {
            return $this->maximum;
        }
    }

    final class VersionParser
    {
        public function getVersion(string $spec): Version
        {
            [$minimum, $maximum] = $spec === '*' ? ['', ''] : explode(' ', $spec . ' ');
            return new Version(substr($minimum, 2), substr($maximum, 2));
        }
    }
}

namespace OC\App\AppStore\Fetcher {
    abstract class Fetcher
    {
        protected $fileName;
        protected object $appData;

        protected function fetch($ETag, $content, $allowUnstable = false): array
        {
            return ['data' => json_decode(\OCP\Server::$store, true)];
        }

        public function get($allowUnstable = false): array
        {
            if ($this->fileName === 'apps.json') {
                throw new \LogicException('the shared store cache would hold the pinned list');
            }
            return json_decode(\OCP\Server::$cache, true) ?? $this->fetch('', '', $allowUnstable)['data'] ?? [];
        }

        protected function getVersion()
        {
            return '34.0.7.2';
        }
    }

    class AppFetcher extends Fetcher
    {
        public function __construct()
        {
            $this->fileName = 'apps.json';
            $this->appData = new \OCP\Files\CachedList();
        }

        protected function fetch($ETag, $content, $allowUnstable = false): array
        {
            throw new \LogicException('AppFetcher::fetch keeps only the newest release');
        }
    }
}

namespace OC\Console {
    final class Application
    {
        public static string $leaves = '';
        public static int $code = 0;
        public static ?\Throwable $migration = null;

        public function loadCommands(object $input, object $output): void
        {
        }

        public function setAutoExit(bool $exit): void
        {
        }

        public function run(object $input): int
        {
            [, $command, $app] = $input->argv;
            [$offered] = \OCP\Server::get(\OC\App\AppStore\Fetcher\AppFetcher::class)->get();
            $versions = array_column($offered['releases'], 'version');
            \OCP\App\IAppManager::$installed = self::$leaves ?: $versions[0];
            echo "occ $command $app from " . implode(', ', $versions) . "\n";
            if (self::$migration !== null) {
                throw self::$migration;
            }
            \OCP\App\IAppManager::$recorded = \OCP\App\IAppManager::$installed;
            return self::$code;
        }
    }
}

namespace OCP\App {
    final class IAppManager
    {
        public static string $installed;
        public static string $recorded;

        public function getAppVersion(string $app, bool $useCache): string
        {
            return self::$installed;
        }

        public function isUpgradeRequired(string $app): bool
        {
            return self::$installed !== '0' && self::$installed !== self::$recorded;
        }
    }
}

namespace OCP\Files {
    final class CachedList
    {
        public function getFolder(string $path): self
        {
            return $this;
        }

        public function getFile(string $name): self
        {
            return $this;
        }

        public function delete(): void
        {
            \OCP\Server::$cache = '';
        }
    }
}

namespace OCP {
    final class Server
    {
        public static string $store;
        public static string $cache = '';
        public static array $services = [];

        public function registerService(string $id, \Closure $service): void
        {
            self::$services[$id] = $service;
        }

        public static function get(string $id): object
        {
            return isset(self::$services[$id]) ? self::$services[$id]() : new $id();
        }
    }
}

namespace Symfony\Component\Console\Input {
    final class ArgvInput
    {
        public function __construct(public array $argv)
        {
        }
    }
}

namespace Symfony\Component\Console\Output {
    final class ConsoleOutput
    {
    }
}

namespace {
    use OC\Console\Application;
    use OCP\App\IAppManager;
    use OCP\Server;
    use PHPUnit\Framework\TestCase;

    final class OC
    {
        public static Server $server;
    }

    final class InstallPinnedAppTest extends TestCase
    {
        public static function setUpBeforeClass(): void
        {
            require_once dirname(__DIR__, 5) . '/files/php/utils/install_pinned_app.php';
        }

        protected function setUp(): void
        {
            OC::$server = new Server();
            Server::$services = [];
            Server::$cache = '';
            Application::$leaves = '';
            Application::$code = 0;
            Application::$migration = null;
        }

        /**
         * @param string $platform the Nextcloud range the release names
         * @param string $php the PHP range the release names
         * @return array<string, mixed> one release as the store lists it
         */
        private static function release(string $version, string $platform = '>=33 <=34', string $php = '*'): array
        {
            return [
                'version' => $version,
                'rawPlatformVersionSpec' => $platform,
                'rawPhpVersionSpec' => $php,
                'download' => "https://example.test/$version.tar.gz",
                'signature' => 'c2lnbmF0dXJl',
                'isNightly' => false,
            ];
        }

        /**
         * @param string $installed the version on disk, "0" for none
         * @param string $pinned the pinned release
         * @param string|null $store the store's raw answer, null for the default listing
         * @return array{0: string, 1: int} what the step prints, and its exit code
         */
        private function install(string $installed, string $pinned, ?string $store = null): array
        {
            IAppManager::$installed = $installed;
            IAppManager::$recorded = $installed;
            Server::$store = $store ?? (string) json_encode([
                ['id' => 'other', 'certificate' => 'c', 'releases' => [self::release('3.0.0')]],
                ['id' => 'bbb', 'certificate' => 'c', 'releases' => [
                    self::release('4.0.0', '>=35 <=36'),
                    self::release('3.2.0-beta.1'),
                    [...self::release('3.1.9'), 'isNightly' => true],
                    self::release('3.1.5', '>=35 <=36'),
                    self::release('3.0.9'),
                    self::release('3.1.0'),
                    self::release('3.0.0', php: '>=8.1'),
                    self::release('2.9.0', php: '>=5.6 <=7.4'),
                    self::release('2.0.0', '>=30 <=31'),
                ]],
            ]);
            return $this->attempt($pinned);
        }

        /**
         * @param string $pinned the pinned release
         * @return array{0: string, 1: int} what one attempt prints, and its exit code
         */
        private function attempt(string $pinned): array
        {
            ob_start();
            $code = installPinnedApp('bbb', $pinned);

            return [(string) ob_get_clean(), $code];
        }

        public function testAMissingAppIsInstalledFromThePinnedReleaseAlone(): void
        {
            $this->assertSame(["occ app:install bbb from 3.0.0\n", 0], $this->install('0', '3.0.0'));
        }

        public function testAnOlderReleaseIsUpdatedToThePin(): void
        {
            $this->assertSame(["occ app:update bbb from 3.0.0\n", 0], $this->install('2.9.4', '3.0.0'));
        }

        public function testThePinnedReleaseIsLeftAlone(): void
        {
            $this->assertSame(["bbb 3.0.0 already installed\n", 0], $this->install('3.0.0', '3.0.0'));
        }

        public function testANewerReleaseIsKeptAndNamed(): void
        {
            $this->assertSame(
                ["bbb 3.1.0 already installed, newer than the pinned 3.0.0\n", 0],
                $this->install('3.1.0', '3.0.0')
            );
        }

        public function testAReleaseForAnotherServerOrPhpIsReportedAsIncompatible(): void
        {
            foreach (['4.0.0', '2.9.0', '2.0.0'] as $pinned) {
                $this->assertSame(
                    ["Error: bbb $pinned is not compatible with this version of the server\n", 1],
                    $this->install('0', $pinned)
                );
            }
        }

        public function testADroppedPinIsReplacedByTheNewestStableReleaseOfItsMajor(): void
        {
            $this->assertSame(
                ["the app store dropped bbb 3.0.5, taking 3.1.0\nocc app:update bbb from 3.1.0\n", 0],
                $this->install('2.9.4', '3.0.5')
            );
        }

        public function testADroppedPinWithoutANewerReleaseOfItsMajorIsAnError(): void
        {
            $this->assertSame(["Error: the app store lists no release 3.2.0 of bbb\n", 1], $this->install('2.9.4', '3.2.0'));
        }

        public function testAnAppTheStoreDoesNotListIsAnError(): void
        {
            $gone = (string) json_encode([['id' => 'other', 'certificate' => 'c', 'releases' => [self::release('3.0.0')]]]);

            $this->assertSame(["Error: the app store lists no release 3.0.0 of bbb\n", 1], $this->install('0', '3.0.0', $gone));
        }

        public function testABrokenStoreAnswerIsAnError(): void
        {
            foreach (['<html>502 Bad Gateway</html>', '', '[]', '{"detail": "Request was throttled."}'] as $answer) {
                $this->assertSame(
                    ["Error: the app store delivered no app list\n", 1],
                    $this->install('0', '3.0.0', $answer)
                );
            }
        }

        public function testAnAppEntryWithoutItsFieldsIsAnError(): void
        {
            [$output, $code] = $this->install('0', '3.0.0', '["bbb"]');

            $this->assertStringStartsWith('Error: ', $output);
            $this->assertSame(1, $code);
        }

        public function testAReleaseNewerThanTheCachedListIsReadFromTheStore(): void
        {
            Server::$cache = (string) json_encode([['id' => 'bbb', 'certificate' => 'c', 'releases' => [self::release('2.9.4')]]]);

            $this->assertSame(["occ app:update bbb from 3.0.0\n", 0], $this->install('2.9.4', '3.0.0'));
        }

        public function testAMigrationThatBreaksFailsTheFirstAndTheNextAttempt(): void
        {
            Application::$migration = new \Error('no such column');

            $this->assertSame(
                ["occ app:update bbb from 3.0.0\nError: no such column\n", 1],
                $this->install('2.9.4', '3.0.0')
            );
            $this->assertSame(
                ["Error: the files of bbb are at 3.0.0, but its migrations did not finish; run occ upgrade\n", 1],
                $this->attempt('3.0.0')
            );
        }

        public function testAFailedOccCallKeepsItsExitCode(): void
        {
            Application::$code = 1;

            $this->assertSame(["occ app:install bbb from 3.0.0\n", 1], $this->install('0', '3.0.0'));
        }

        public function testAnAppThatDoesNotEndUpAtThePinFails(): void
        {
            Application::$leaves = '2.9.4';

            $this->assertSame(
                ["occ app:update bbb from 3.0.0\nError: bbb is at 2.9.4 instead of 3.0.0\n", 1],
                $this->install('2.9.4', '3.0.0')
            );
        }
    }
}
