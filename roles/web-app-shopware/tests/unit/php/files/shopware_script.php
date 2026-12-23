<?php

declare(strict_types=1);

use PHPUnit\Framework\Assert;

final class ShopwareScript
{
    /**
     * @param string $source the PHP source the php process reads on stdin
     * @param array<string, string> $environment the script's environment; PATH is added unless it is set
     * @param string|null $prepend a file the php process runs before the source, or null for none
     * @return array{0: string, 1: string, 2: int} stdout, stderr and exit code
     */
    public static function pipe(string $source, array $environment, ?string $prepend = null): array
    {
        $process = proc_open(
            $prepend === null ? [PHP_BINARY] : [PHP_BINARY, '-d', "auto_prepend_file={$prepend}"],
            [0 => ['pipe', 'r'], 1 => ['pipe', 'w'], 2 => ['pipe', 'w']],
            $pipes,
            null,
            $environment + ['PATH' => (string) getenv('PATH')]
        );
        fwrite($pipes[0], $source);
        fclose($pipes[0]);
        $stdout = (string) stream_get_contents($pipes[1]);
        $stderr = (string) stream_get_contents($pipes[2]);
        fclose($pipes[1]);
        fclose($pipes[2]);

        return [$stdout, $stderr, proc_close($process)];
    }

    /**
     * @param string $name the infix of the temp root shopware-<name>-<random> that holds the stub and its log
     * @param string $stub the PHP the php process runs before the source; it writes its JSON log to STUB_LOG
     * @param string $source the PHP source the php process reads on stdin
     * @param array<string, string> $environment the script's environment; STUB_LOG and PATH are added unless set
     * @return array{0: string, 1: string, 2: int, 3: mixed} stdout, stderr, exit code and the decoded stub log
     */
    public static function stubbed(string $name, string $stub, string $source, array $environment): array
    {
        $root = sys_get_temp_dir() . "/shopware-{$name}-" . bin2hex(random_bytes(8));
        mkdir($root);
        file_put_contents("$root/stub.php", $stub);

        [$stdout, $stderr, $code] = self::pipe($source, $environment + ['STUB_LOG' => "$root/log.json"], "$root/stub.php");

        $log = json_decode((string) file_get_contents("$root/log.json"), true);
        unlink("$root/log.json");
        unlink("$root/stub.php");
        rmdir($root);

        return [$stdout, $stderr, $code, $log];
    }

    /**
     * @param string $path the absolute path of dal.php
     * @param list<string> $stubbed the dal.php functions a prepended stub defines instead
     * @return string dal.php without trailing whitespace, each stubbed function renamed to unused_<name>
     */
    public static function dal(string $path, array $stubbed): string
    {
        $head = rtrim((string) file_get_contents($path));
        foreach ($stubbed as $function) {
            $head = str_replace("function {$function}(", "function unused_{$function}(", $head, $replaced);
            Assert::assertSame(1, $replaced, "dal.php MUST reach Shopware through exactly one {$function}() function");
        }

        return $head;
    }
}
