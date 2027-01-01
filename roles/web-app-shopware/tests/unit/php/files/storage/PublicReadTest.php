<?php

declare(strict_types=1);

use PHPUnit\Framework\TestCase;

require_once dirname(__DIR__) . '/shopware_script.php';

final class PublicReadTest extends TestCase
{
    private const DAL = '/roles/web-app-shopware/files/php/dal.php';

    private const SCRIPT = '/roles/web-app-shopware/files/php/storage/public_read.php';

    private const PICTURE = 'public/media/01/product 1.jpg';

    private const THEME = 'theme/all.css';

    private const INVOICE = 'private/documents/invoice.pdf';

    private const MARKER = 'private/infinito/public-read';

    /**
     * @param string $root the folder of the bucket a filesystem lies in
     * @return array<string, mixed> a filesystem of shopware.yaml
     */
    private static function filesystem(string $root): array
    {
        return ['type' => 'amazon-s3', 'config' => [
            'bucket' => 'shop',
            'region' => 'us-east-1',
            'endpoint' => 'http://store:8333',
            'root' => $root,
            'credentials' => ['key' => 'key', 'secret' => 'secret'],
        ]];
    }

    /**
     * @param array<string, array<string, mixed>> $objects the stored objects by key
     * @return array{0: string, 1: int, 2: array<string, array<string, mixed>>} stdout, exit code and the objects afterwards
     */
    private function open(array $objects): array
    {
        $root = dirname(__DIR__, 7);
        $source = ShopwareScript::dal($root . self::DAL, ['container']) . "\n" . (string) file_get_contents($root . self::SCRIPT);
        $stub = (string) file_get_contents(__DIR__ . '/fixtures/object_store.php');
        [$stdout, , $code, $stored] = ShopwareScript::stubbed('public-read', $stub, $source, [
            'STUB_OBJECTS' => (string) json_encode($objects),
            'STUB_FILESYSTEMS' => (string) json_encode([
                'allowed_extensions' => ['jpg'],
                'temp' => ['type' => 'local', 'config' => ['root' => '/tmp']],
                'public' => self::filesystem('public'),
                'private' => ['visibility' => 'private'] + self::filesystem('private'),
                'theme' => self::filesystem('theme'),
                'export' => ['visibility' => 'private'] + self::filesystem('export'),
            ]),
        ]);

        return [trim($stdout), $code, $stored];
    }

    public function testAPictureOfRelease17IsReadableAndAPrivateFileIsNot(): void
    {
        [$stdout, $code, $stored] = $this->open([
            self::PICTURE => ['acl' => null, 'type' => 'image/jpeg'],
            self::THEME => ['acl' => null, 'type' => 'text/css'],
            self::INVOICE => ['acl' => null, 'type' => 'application/pdf'],
            'export/orders.csv' => ['acl' => null, 'type' => 'text/csv'],
        ]);

        $this->assertSame(0, $code);
        $this->assertSame('granted 2', $stdout);
        $this->assertSame(['acl' => 'public-read', 'type' => 'image/jpeg'], $stored[self::PICTURE]);
        $this->assertSame(['acl' => 'public-read', 'type' => 'text/css'], $stored[self::THEME]);
        $this->assertNull($stored[self::INVOICE]['acl']);
        $this->assertNull($stored['export/orders.csv']['acl']);
        $this->assertSame('private', $stored[self::MARKER]['acl']);
    }

    public function testASecondDeployTouchesNoObject(): void
    {
        [, , $stored] = $this->open([self::PICTURE => ['acl' => null, 'type' => 'image/jpeg']]);
        $stored['public/media/hidden.jpg'] = ['acl' => 'private', 'type' => 'image/jpeg'];

        $this->assertSame(['unchanged', 0, $stored], $this->open($stored));
    }

    public function testAPictureDeletedMeanwhileDoesNotStopTheRest(): void
    {
        [$stdout, $code, $stored] = $this->open([
            'public/media/deleted.jpg' => ['acl' => null, 'type' => 'image/jpeg', 'status' => 404],
            self::PICTURE => ['acl' => null, 'type' => 'image/jpeg'],
        ]);

        $this->assertSame(['granted 1', 0], [$stdout, $code]);
        $this->assertSame('public-read', $stored[self::PICTURE]['acl']);
    }

    public function testARefusedPictureFailsTheRunAndTheNextOneStartsAgain(): void
    {
        [$stdout, $code, $stored] = $this->open([self::PICTURE => ['acl' => null, 'type' => 'image/jpeg', 'status' => 503]]);

        $this->assertSame(['', 1], [$stdout, $code]);
        $this->assertArrayNotHasKey(self::MARKER, $stored);
    }
}
