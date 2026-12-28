const CORE = 'file:///app/dist/core'

/**
 * Args:
 *   object: {bucket, key} of a stored file.
 *   status: HTTP status an unsigned request for it answers with.
 * Returns: whether everybody can read the file.
 */
function isReadable({ bucket, key }, status) {
    if (status === 200) {
        return true
    }
    if ([401, 403, 404].includes(status)) {
        return false
    }
    throw new Error(`the object store answered an unsigned request for ${bucket}/${key} with HTTP ${status}`)
}

/**
 * Args:
 *   video: {isPrivate, objects}, objects being {bucket, key} of its stored files.
 *   probe: async (object) => HTTP status of an unsigned request for it.
 *   store: async (object, isPrivate) => gives the stored file that access,
 *     false when the file is gone.
 * Returns: the number of files whose access changed.
 */
async function align(video, probe, store) {
    let changed = 0
    for (const object of video.objects) {
        if (isReadable(object, await probe(object)) !== video.isPrivate) {
            continue
        }
        if (await store(object, video.isPrivate)) {
            changed += 1
        }
    }
    return changed
}

async function main() {
    const { FileStorage } = await import('@peertube/peertube-models')
    const { CopyObjectCommand } = await import('@aws-sdk/client-s3')
    const { CONFIG } = await import(`${CORE}/initializers/config.js`)
    const { initDatabaseModels } = await import(`${CORE}/initializers/database.js`)
    const { VideoModel } = await import(`${CORE}/models/video/video.js`)
    const { Redis } = await import(`${CORE}/lib/redis/index.js`)
    const { VideoPathManager } = await import(`${CORE}/lib/video-path-manager.js`)
    const { listHLSFileKeysOf } = await import(`${CORE}/lib/object-storage/index.js`)
    const { getObjectStorageContentType } = await import(`${CORE}/lib/object-storage/content-type.js`)
    const { buildCopySource, buildKey, getACL, getClient, getEndpoint, isObjectNotFoundError } = await import(
        `${CORE}/lib/object-storage/shared/index.js`
    )

    await initDatabaseModels(true)
    Redis.Instance.init()
    const client = await getClient()

    const probe = async ({ bucket, key }) => {
        const response = await fetch(`${getEndpoint()}/${buildCopySource(bucket, key)}`, { method: 'HEAD' })
        return response.status
    }
    const store = async ({ bucket, key }, isPrivate) => {
        try {
            await client.send(
                new CopyObjectCommand({
                    Bucket: bucket,
                    Key: key,
                    CopySource: buildCopySource(bucket, key),
                    ACL: getACL(isPrivate),
                    ContentType: getObjectStorageContentType(key),
                    MetadataDirective: 'REPLACE'
                })
            )
            return true
        } catch (error) {
            if (isObjectNotFoundError(error)) {
                return false
            }
            throw error
        }
    }
    const objectsOf = async (video) => {
        const { WEB_VIDEOS, STREAMING_PLAYLISTS } = CONFIG.OBJECT_STORAGE
        const objects = video.VideoFiles.filter((file) => file.storage === FileStorage.OBJECT_STORAGE).map((file) => ({
            bucket: WEB_VIDEOS.BUCKET_NAME,
            key: buildKey(file.filename, WEB_VIDEOS)
        }))
        if (video.getHLSPlaylist()?.storage === FileStorage.OBJECT_STORAGE) {
            for (const key of await listHLSFileKeysOf(video)) {
                objects.push({ bucket: STREAMING_PLAYLISTS.BUCKET_NAME, key })
            }
        }
        return objects
    }
    const releaseArrived = () => Redis.Instance.getClient().ping()

    const local = await VideoModel.unscoped().findAll({ attributes: ['uuid'], where: { remote: false, isLive: false } })
    let changed = 0
    for (const { uuid } of local) {
        const release = await VideoPathManager.Instance.lockFiles(uuid)
        try {
            const video = await VideoModel.loadFull(uuid)
            if (video) {
                changed += await align(
                    { isPrivate: video.hasPrivateStaticPath(), objects: await objectsOf(video) },
                    probe,
                    store
                )
            }
        } finally {
            release()
            await releaseArrived()
        }
    }
    console.log(changed > 0 ? `CHANGED ${changed}` : 'OK')
}

if (require.main === undefined) {
    main().then(
        () => process.exit(0),
        (error) => {
            process.stderr.write(`FAILED ${[error.message, error.cause?.message].filter(Boolean).join(': ')}\n`)
            process.exit(1)
        }
    )
}

module.exports = { align, isReadable }
