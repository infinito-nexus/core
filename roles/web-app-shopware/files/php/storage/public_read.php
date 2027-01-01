<?php
/**
 * Gives every object of the public filesystems the access right "public-read", once per bucket: the marker
 * of a finished run lies in the private filesystem, so a bucket restored from an older backup runs again.
 *
 * Output: "granted <count>" or "unchanged"
 */

/**
 * @param array<string, mixed> $config the "config" of an amazon-s3 filesystem in shopware.yaml
 * @return AsyncAws\S3\S3Client the client of its object store
 */
function store(array $config): AsyncAws\S3\S3Client
{
    return new AsyncAws\S3\S3Client([
        'region' => $config['region'],
        'endpoint' => $config['endpoint'],
        'pathStyleEndpoint' => 'true',
        'accessKeyId' => $config['credentials']['key'],
        'accessKeySecret' => $config['credentials']['secret'],
    ]);
}

/**
 * @param AsyncAws\S3\S3Client $client the client of the object store
 * @param string $bucket the bucket of the object
 * @param string $key the key of the object
 * @return bool false when the object is gone
 */
function grant(AsyncAws\S3\S3Client $client, string $bucket, string $key): bool
{
    try {
        $stored = $client->headObject(['Bucket' => $bucket, 'Key' => $key]);
        $client->copyObject([
            'Bucket' => $bucket,
            'Key' => $key,
            'CopySource' => implode('/', array_map('rawurlencode', explode('/', "{$bucket}/{$key}"))),
            'ACL' => 'public-read',
            'MetadataDirective' => 'REPLACE',
            'ContentType' => $stored->getContentType(),
            'CacheControl' => $stored->getCacheControl(),
            'ContentDisposition' => $stored->getContentDisposition(),
            'Metadata' => $stored->getMetadata(),
        ])->resolve();
    } catch (AsyncAws\Core\Exception\Http\HttpException $exception) {
        if ($exception->getCode() === 404) {
            return false;
        }
        throw $exception;
    }

    return true;
}

echo guarded('open the public files of the object store', static function (): string {
    $filesystems = array_filter(
        container()->getParameter('shopware.filesystem'),
        static fn (mixed $filesystem): bool => is_array($filesystem) && ($filesystem['type'] ?? null) === 'amazon-s3'
    );
    $private = $filesystems['private']['config'];
    $marker = ['Bucket' => $private['bucket'], 'Key' => "{$private['root']}/infinito/public-read"];
    if (store($private)->objectExists($marker)->isSuccess()) {
        return "unchanged\n";
    }

    $granted = 0;
    foreach ($filesystems as $name => $filesystem) {
        if ($name === 'private' || ($filesystem['visibility'] ?? null) === 'private') {
            continue;
        }
        ['bucket' => $bucket, 'root' => $root] = $filesystem['config'];
        $client = store($filesystem['config']);
        foreach ($client->listObjectsV2(['Bucket' => $bucket, 'Prefix' => "{$root}/"])->getContents() as $object) {
            $granted += (int) grant($client, $bucket, $object->getKey());
        }
    }
    store($private)->putObject($marker + ['Body' => '', 'ACL' => 'private'])->resolve();

    return "granted {$granted}\n";
});
