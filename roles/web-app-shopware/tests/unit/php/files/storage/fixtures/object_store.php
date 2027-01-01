<?php
/**
 * An object store held in memory, and a Shopware container that knows only its filesystems.
 *
 * Env:
 *   STUB_FILESYSTEMS  the "filesystem" section of shopware.yaml as JSON
 *   STUB_OBJECTS      key => {acl, type, status} as JSON; a status is the HTTP answer to every read of the object
 *   STUB_LOG          file the objects are written to at the end, as JSON
 */

namespace AsyncAws\Core\Exception\Http {
    interface HttpException extends \Throwable
    {
    }
}

namespace AsyncAws\S3 {
    final class Refusal extends \RuntimeException implements \AsyncAws\Core\Exception\Http\HttpException
    {
    }

    final class Answer
    {
        /**
         * @param array<string, mixed> $values the value of every getter, by its name without "get"
         */
        public function __construct(private array $values)
        {
        }

        public function __call(string $method, array $arguments): mixed
        {
            return $this->values[preg_replace('/^(get|is)/', '', $method)] ?? null;
        }
    }

    final class S3Client
    {
        public static array $objects = [];

        /**
         * @param array<string, string> $configuration the credentials and the address of the store
         */
        public function __construct(array $configuration)
        {
            if ([$configuration['accessKeyId'], $configuration['accessKeySecret']] !== ['key', 'secret']) {
                throw new Refusal('InvalidAccessKeyId', 403);
            }
        }

        public function objectExists(array $input): Answer
        {
            return new Answer(['Success' => isset(self::$objects[$input['Key']])]);
        }

        public function listObjectsV2(array $input): Answer
        {
            $keys = array_filter(
                array_keys(self::$objects),
                static fn (string $key): bool => str_starts_with($key, $input['Prefix'])
            );

            return new Answer(['Contents' => array_map(static fn (string $key): Answer => new Answer(['Key' => $key]), $keys)]);
        }

        public function headObject(array $input): Answer
        {
            $object = self::$objects[$input['Key']];
            if (isset($object['status'])) {
                throw new Refusal("HTTP {$object['status']}", $object['status']);
            }

            return new Answer(['ContentType' => $object['type'], 'Metadata' => []]);
        }

        public function copyObject(array $input): Answer
        {
            if (rawurldecode($input['CopySource']) !== "{$input['Bucket']}/{$input['Key']}" || str_contains($input['CopySource'], ' ')) {
                throw new Refusal('NoSuchKey', 400);
            }
            self::$objects[$input['Key']] = ['acl' => $input['ACL'], 'type' => $input['ContentType']];

            return new Answer([]);
        }

        public function putObject(array $input): Answer
        {
            self::$objects[$input['Key']] = ['acl' => $input['ACL'], 'type' => null];

            return new Answer([]);
        }
    }
}

namespace {
    AsyncAws\S3\S3Client::$objects = json_decode((string) getenv('STUB_OBJECTS'), true);

    function container(): object
    {
        return new class () {
            public function getParameter(string $name): array
            {
                return ['shopware.filesystem' => json_decode((string) getenv('STUB_FILESYSTEMS'), true)][$name];
            }
        };
    }

    register_shutdown_function(static function (): void {
        file_put_contents((string) getenv('STUB_LOG'), json_encode(AsyncAws\S3\S3Client::$objects));
    });
}
