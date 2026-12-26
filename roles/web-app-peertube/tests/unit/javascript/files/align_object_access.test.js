const test = require('node:test')
const assert = require('node:assert/strict')
const path = require('node:path')

const { align, isReadable } = require(
    path.resolve(__dirname, '../../../../../../roles/web-app-peertube/files/javascript/align_object_access.js')
)

const FILE = { bucket: 'peertube', key: 'web-videos/a.mp4' }
const PLAYLIST = { bucket: 'peertube', key: 'streaming-playlists/hls/a/b.m3u8' }

function bucket(files) {
    const access = new Map(files)
    const writes = []
    return {
        writes,
        probe: async ({ key }) => ({ public: 200, private: 403, gone: 403 })[access.get(key)],
        store: async ({ key }, isPrivate) => {
            if (access.get(key) === 'gone') {
                return false
            }
            writes.push(key)
            access.set(key, isPrivate ? 'private' : 'public')
            return true
        },
        access: (key) => access.get(key)
    }
}

test('every file of a video published after a private upload becomes readable', async () => {
    const store = bucket([[FILE.key, 'private'], [PLAYLIST.key, 'private']])
    assert.equal(await align({ isPrivate: false, objects: [FILE, PLAYLIST] }, store.probe, store.store), 2)
    assert.equal(store.access(FILE.key), 'public')
    assert.equal(store.access(PLAYLIST.key), 'public')
})

test('every file of a video made private after a public upload is closed', async () => {
    const store = bucket([[FILE.key, 'public'], [PLAYLIST.key, 'private']])
    assert.equal(await align({ isPrivate: true, objects: [FILE, PLAYLIST] }, store.probe, store.store), 1)
    assert.equal(store.access(FILE.key), 'private')
    assert.deepEqual(store.writes, [FILE.key])
})

test('a second run writes nothing', async () => {
    const store = bucket([[FILE.key, 'private'], [PLAYLIST.key, 'public']])
    const video = { isPrivate: false, objects: [FILE, PLAYLIST] }
    await align(video, store.probe, store.store)
    assert.equal(await align(video, store.probe, store.store), 0)
    assert.deepEqual(store.writes, [FILE.key])
})

test('a file the bucket lost does not stop the files after it and is not counted', async () => {
    const store = bucket([[FILE.key, 'gone'], [PLAYLIST.key, 'private']])
    assert.equal(await align({ isPrivate: false, objects: [FILE, PLAYLIST] }, store.probe, store.store), 1)
    assert.equal(store.access(PLAYLIST.key), 'public')
})

test('a video without a stored file asks the bucket nothing', async () => {
    const refuse = async () => assert.fail('the bucket was asked')
    assert.equal(await align({ isPrivate: true, objects: [] }, refuse, refuse), 0)
})

test('only an answer of 200 means that everybody can read the file', () => {
    assert.equal(isReadable(FILE, 200), true)
    assert.equal(isReadable(FILE, 401), false)
    assert.equal(isReadable(FILE, 403), false)
    assert.equal(isReadable(FILE, 404), false)
})

test('an unknown answer stops the run before a write and names the file', async () => {
    const refuse = async () => assert.fail('the file was written')
    await assert.rejects(
        align({ isPrivate: false, objects: [FILE, PLAYLIST] }, async ({ key }) => (key === FILE.key ? 200 : 503), refuse),
        /peertube\/streaming-playlists\/hls\/a\/b\.m3u8 with HTTP 503/
    )
})
