<?php

declare(strict_types=1);

namespace Infinito\Tests\WordPress;

use PHPUnit\Framework\TestCase;

final class SchemaPendingTest extends TestCase
{
    private const SCRIPT = '/roles/web-app-wordpress/files/php/schema_pending.php';

    private const UPGRADE = <<<'PHP'
        <?php
        function dbDelta($queries, $execute)
        {
            $GLOBALS['state']['executes'][] = $execute;
            return $GLOBALS['state']['pending'][$queries] ?? [];
        }
        function wp_get_db_schema($scope, $blog_id = null)
        {
            if ($scope === 'blog' && $GLOBALS['state']['current'] !== $blog_id) {
                return 'read outside its site';
            }
            return $scope === 'blog' ? "blog:$blog_id" : $scope;
        }
        PHP;

    private const HARNESS = <<<'PHP'
        <?php
        $GLOBALS['state'] = json_decode((string) getenv('STUB_STATE'), true);
        $GLOBALS['state']['executes'] = [];
        $GLOBALS['state']['current'] = 1;
        register_shutdown_function(static function () {
            file_put_contents((string) getenv('STUB_OUT'), json_encode($GLOBALS['state']));
        });
        define('ABSPATH', getenv('STUB_ABSPATH') . '/');
        function is_multisite()
        {
            return $GLOBALS['state']['multisite'];
        }
        function get_sites($args)
        {
            $ids = [];
            foreach ($GLOBALS['state']['sites'] as $id => $flags) {
                if (array_filter($flags, static fn ($flag) => ($args[$flag] ?? null) === 0) === []) {
                    $ids[] = (int) $id;
                }
            }
            return $ids;
        }
        function switch_to_blog($id)
        {
            $GLOBALS['state']['current'] = $id;
        }
        function restore_current_blog()
        {
            $GLOBALS['state']['current'] = 1;
        }
        require getenv('STUB_SCRIPT');
        PHP;

    /**
     * @param bool $multisite                         whether the install is a network
     * @param array<int, list<string>> $sites         site ID to its flags (archived, spam, deleted)
     * @param array<string, array<string, string>> $pending dbDelta() result per schema key
     * @return array{0: int, 1: string, 2: array<string, mixed>} exit code, stdout and the state afterwards
     */
    private function runScript(bool $multisite, array $sites, array $pending): array
    {
        $root = sys_get_temp_dir() . '/wordpress-schema-pending-' . bin2hex(random_bytes(6));
        mkdir("$root/wp-admin/includes", 0700, true);
        file_put_contents("$root/wp-admin/includes/upgrade.php", self::UPGRADE);
        $harness = "$root/harness.php";
        $out = "$root/state.json";
        file_put_contents($harness, self::HARNESS);
        $env = [
            'STUB_STATE' => (string) json_encode(['multisite' => $multisite, 'sites' => $sites, 'pending' => $pending]),
            'STUB_OUT' => $out,
            'STUB_ABSPATH' => $root,
            'STUB_SCRIPT' => dirname(__DIR__, 6) . self::SCRIPT,
        ];
        $process = proc_open([PHP_BINARY, $harness], [1 => ['pipe', 'w'], 2 => ['pipe', 'w']], $pipes, null, $env);
        $stdout = (string) stream_get_contents($pipes[1]);
        fclose($pipes[1]);
        fclose($pipes[2]);
        $code = proc_close($process);
        $state = json_decode((string) file_get_contents($out), true, flags: JSON_THROW_ON_ERROR);
        foreach ([$out, $harness, "$root/wp-admin/includes/upgrade.php"] as $file) {
            unlink($file);
        }
        rmdir("$root/wp-admin/includes");
        rmdir("$root/wp-admin");
        rmdir($root);

        return [$code, $stdout, $state];
    }

    public function testASchemaThatMatchesTheCorePrintsNothing(): void
    {
        [$code, $stdout] = $this->runScript(false, [], ['all' => []]);

        self::assertSame([0, ''], [$code, $stdout]);
    }

    public function testEveryPendingStatementIsPrintedOnItsOwnLine(): void
    {
        $pending = ['all' => ['wp_posts.post_name' => 'Changed type of wp_posts.post_name', 'wp_new' => 'Created table wp_new']];

        [$code, $stdout] = $this->runScript(false, [], $pending);

        self::assertSame([0, "Changed type of wp_posts.post_name\nCreated table wp_new\n"], [$code, $stdout]);
    }

    public function testANetworkChecksTheSchemaOfEverySiteInsideThatSite(): void
    {
        $pending = ['all' => [], 'blog:1' => [], 'blog:2' => ['wp_2_posts' => 'Created table wp_2_posts']];

        [$code, $stdout, $state] = $this->runScript(true, [1 => [], 2 => []], $pending);

        self::assertSame([0, "Created table wp_2_posts\n"], [$code, $stdout]);
        self::assertSame(1, $state['current']);
    }

    public function testANetworkSkipsTheSitesItsUpdaterSkips(): void
    {
        $pending = [
            'all' => [],
            'blog:1' => [],
            'blog:2' => ['wp_2_posts' => 'Created table wp_2_posts'],
            'blog:3' => ['wp_3_posts' => 'Created table wp_3_posts'],
            'blog:4' => ['wp_4_posts' => 'Created table wp_4_posts'],
        ];

        [$code, $stdout] = $this->runScript(true, [1 => [], 2 => ['archived'], 3 => ['spam'], 4 => ['deleted']], $pending);

        self::assertSame([0, ''], [$code, $stdout]);
    }

    public function testTheCheckNeverRunsAStatement(): void
    {
        [, , $state] = $this->runScript(true, [1 => [], 2 => []], ['all' => []]);

        self::assertSame([false, false, false], $state['executes']);
    }
}
