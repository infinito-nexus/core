<?php

declare(strict_types=1);

namespace Infinito\Drupal;

use Drupal;
use Drupal\Core\Extension\Requirement\RequirementSeverity;
use PHPUnit\Framework\Attributes\DataProvider;
use PHPUnit\Framework\Attributes\RunTestsInSeparateProcesses;
use PHPUnit\Framework\TestCase;

#[RunTestsInSeparateProcesses]
final class BlockersTest extends TestCase
{
    private string $root;

    protected function setUp(): void
    {
        require_once __DIR__ . '/update_stubs.php';
        $this->root = sys_get_temp_dir() . '/' . uniqid('blockers', true);
        mkdir("{$this->root}/core/includes", recursive: true);
        file_put_contents(
            "{$this->root}/core/includes/install.inc",
            '<?php function drupal_load_updates(): void { Drupal::loadUpdates(); }',
        );
        define('DRUPAL_ROOT', $this->root);
    }

    protected function tearDown(): void
    {
        unlink("{$this->root}/core/includes/install.inc");
        rmdir("{$this->root}/core/includes");
        rmdir("{$this->root}/core");
        rmdir($this->root);
    }

    public static function severities(): iterable
    {
        yield 'no severity' => [null, ''];
        yield 'a warning' => [1, ''];
        yield 'an error' => [2, "Node: Update to 11.0 first.\n"];
    }

    public function testARefusalNamesTheModulesWithoutADescription(): void
    {
        Drupal::$requirements = [['title' => 'Missing', 'value' => ['#markup' => 'book'], 'severity' => 2]];

        self::assertSame("Missing: book\n", self::answer());
    }

    private static function answer(): string
    {
        ob_start();
        require dirname(__DIR__, 4) . '/files/php/blockers.php';

        return ob_get_clean();
    }

    #[DataProvider('severities')]
    public function testOnlyAnErrorBlocksTheUpdate(?int $severity, string $expected): void
    {
        $requirement = ['title' => 'Node', 'description' => ['#markup' => 'Update to 11.0 first.']];
        $forms = $severity === null ? [[]] : [['severity' => $severity], ['severity' => RequirementSeverity::from($severity)]];
        Drupal::$requirements = array_map(static fn (array $form): array => $requirement + $form, $forms);

        self::assertSame(str_repeat($expected, count($forms)), self::answer());
    }
}
