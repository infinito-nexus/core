const test = require('node:test')
const assert = require('node:assert/strict')
const { EventEmitter } = require('node:events')
const { readFileSync } = require('node:fs')
const http = require('node:http')
const Module = require('node:module')
const path = require('node:path')

const ROLE = path.resolve(__dirname, '../../../../../../roles/web-app-n8n')
const { ready } = require(path.join(ROLE, 'files/javascript/signin_log.js')).n8n

const [, FIELD_LIMIT] = readFileSync(path.join(ROLE, 'meta/services.yml'), 'utf8').match(/^ {4}field_limit: (\d+)$/m)
const [, LIMIT_VARIABLE] = readFileSync(path.join(ROLE, 'templates/env.j2'), 'utf8').match(
    /^(\w+)=\{\{ lookup\('config', application_id, 'services\.n8n\.signin_log\.field_limit'\) \}\}$/m
)
const DOCKER_LINE_LIMIT = 16384
const VISITOR = '203.0.113.7'
const ALICE = 'alice@example.org'
const EVENTS = Symbol('EventService')
const LOGGER = Symbol('Logger')

class Layer {
    constructor(_route, _options, handle) {
        this.handle = handle
    }
}

/**
 * @param {string} limit the field limit env.j2 hands to the container.
 * Returns: the app the hook was loaded into, its events and what the n8n
 * logger was told. One listener stands for n8n's audit relay: it registers
 * before the hook and replaces the user of the shared payload.
 */
async function load(limit = FIELD_LIMIT) {
    const events = new EventEmitter()
    events.on('user-logged-in', (payload) => {
        payload.user = { userId: payload.user.id, _email: payload.user.email }
    })
    const errors = []
    const services = new Map([
        [EVENTS, events],
        [LOGGER, { error: (message) => errors.push(message) }]
    ])
    const modules = {
        '@n8n/di': { Container: { get: (token) => services.get(token) } },
        '@n8n/backend-services': { EventService: EVENTS },
        '@n8n/backend-common': { Logger: LOGGER },
        'router/lib/layer': Layer
    }
    const resolved = { n8n: '/stub/n8n/dist/index.js', express: '/stub/express/index.js' }
    const { _load: load, _resolveFilename: resolveFilename } = Module
    Module._load = function (request, ...rest) {
        return Object.hasOwn(modules, request) ? modules[request] : load.call(this, request, ...rest)
    }
    Module._resolveFilename = function (request, ...rest) {
        return Object.hasOwn(resolved, request) ? resolved[request] : resolveFilename.call(this, request, ...rest)
    }
    process.env[LIMIT_VARIABLE] = limit
    const app = { router: { stack: [] } }
    try {
        await ready[0].call({}, { app })
    } finally {
        Module._load = load
        Module._resolveFilename = resolveFilename
    }
    return { app, events, errors }
}

/**
 * @param {Function} act runs while stdout is recorded.
 * @param {Function} write stands in for process.stdout.write.
 * Returns: the JSON lines the hook wrote.
 */
async function record(act, write = () => true) {
    const lines = []
    const original = process.stdout.write
    process.stdout.write = (chunk, ...rest) => {
        if (typeof chunk !== 'string' || !chunk.startsWith('{"event"')) return original.call(process.stdout, chunk, ...rest)
        lines.push(chunk)
        return write()
    }
    try {
        await act()
    } finally {
        process.stdout.write = original
    }
    return lines
}

/**
 * @param {object} loaded what load() returned.
 * @param {Function} answer n8n's part: gets the events, the request and the response.
 * @param {object} request path, headers and body the visitor sends.
 * Returns: the status the visitor got.
 */
async function send({ app, events }, answer, { path: target = '/rest/login', headers = {}, body = {} } = {}) {
    let closed
    const done = new Promise((resolve) => (closed = resolve))
    const server = http.createServer((req, res) => {
        req.ip = req.headers['x-forwarded-for']
        req.originalUrl = req.url
        res.once('close', () => setImmediate(closed))
        app.router.stack[0].handle(req, res, async () => {
            const chunks = []
            for await (const chunk of req) chunks.push(chunk)
            req.body = JSON.parse(Buffer.concat(chunks).toString())
            await answer(events, req, res)
            res.end()
        })
    })
    await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve))
    try {
        return await new Promise((resolve, reject) => {
            const outgoing = http.request(
                {
                    port: server.address().port,
                    host: '127.0.0.1',
                    path: target,
                    method: 'POST',
                    headers: { 'x-forwarded-for': VISITOR, ...headers }
                },
                (res) => res.resume().once('end', () => done.then(() => resolve(res.statusCode)))
            )
            outgoing.once('error', reject)
            outgoing.end(Buffer.from(JSON.stringify(body)))
        })
    } finally {
        server.close()
    }
}

const wrongPassword = (events, req, res) => {
    events.emit('user-login-failed', {
        authenticationMethod: 'email',
        userEmail: req.body.emailOrLdapLoginId,
        reason: 'wrong credentials',
        reasonCode: 'wrong_credentials'
    })
    res.statusCode = 401
}

const refuse = (status) => (_events, _req, res) => {
    res.statusCode = status
}

test('a wrong password leaves one line with the visitor and the account', async () => {
    const loaded = await load()
    const lines = await record(() => send(loaded, wrongPassword, { body: { emailOrLdapLoginId: ALICE, password: 'x' } }))
    assert.equal(lines.length, 1)
    assert.deepEqual(JSON.parse(lines[0]), {
        event: 'user-login-failed',
        address: VISITOR,
        account: ALICE,
        method: 'email',
        reason: 'wrong_credentials'
    })
})

test('a good sign-in names the account although the audit relay rewrites it', async () => {
    const loaded = await load()
    const lines = await record(() =>
        send(loaded, (events) =>
            events.emit('user-logged-in', {
                user: { id: 'u-1', email: ALICE, role: { slug: 'global:owner' } },
                authenticationMethod: 'email'
            })
        )
    )
    assert.equal(lines.length, 1)
    assert.deepEqual(JSON.parse(lines[0]), {
        event: 'user-logged-in',
        address: VISITOR,
        account: ALICE,
        role: 'global:owner',
        method: 'email'
    })
})

for (const target of ['/rest/login', '/REST/Login/', '/rest/login?token=hidden']) {
    test(`a sign-in n8n turns down without an event is reported at ${target}`, async () => {
        const loaded = await load()
        const lines = await record(() =>
            send(loaded, refuse(429), { path: target, body: { emailOrLdapLoginId: ALICE, password: 'hidden' } })
        )
        assert.deepEqual(lines.map(JSON.parse), [
            { event: 'request-refused', address: VISITOR, account: ALICE, endpoint: '/rest/login', status: '429' }
        ])
    })
}

for (const [body, event] of [
    [{}, 'second-factor-asked'],
    [{ mfaCode: '123456' }, 'request-refused'],
    [{ mfaRecoveryCode: 'hidden' }, 'request-refused']
]) {
    test(`a right password with ${Object.keys(body)[0] ?? 'no second factor'} is reported as ${event}`, async () => {
        const loaded = await load()
        const lines = await record(() =>
            send(loaded, refuse(401), { body: { emailOrLdapLoginId: ALICE, password: 'hidden', ...body } })
        )
        assert.deepEqual(lines.map(JSON.parse), [
            { event, address: VISITOR, account: ALICE, endpoint: '/rest/login', status: '401' }
        ])
    })
}

for (const target of ['/oauth/token', '/oauth/revoke', '/mcp-oauth/token', '/mcp-oauth/revoke']) {
    test(`a wrong client secret is reported at ${target}`, async () => {
        const loaded = await load()
        const lines = await record(() =>
            send(loaded, refuse(400), { path: target, body: { client_id: 'c-1', client_secret: 'hidden', token: 'hidden' } })
        )
        assert.deepEqual(lines.map(JSON.parse), [
            { event: 'request-refused', address: VISITOR, account: 'c-1', endpoint: target, status: '400' }
        ])
    })
}

test('an account that is no text is left out', async () => {
    const loaded = await load()
    const lines = await record(() =>
        send(loaded, refuse(400), { body: { emailOrLdapLoginId: { password: 'hidden' } } })
    )
    assert.deepEqual(lines.map(JSON.parse), [
        { event: 'request-refused', address: VISITOR, endpoint: '/rest/login', status: '400' }
    ])
})

test('a refused webhook credential names neither its path nor its secrets', async () => {
    const loaded = await load()
    const lines = await record(() =>
        send(loaded, refuse(403), {
            path: '/webhook/hidden-path?token=hidden',
            headers: { authorization: 'Basic hidden', cookie: 'n8n-auth=hidden' }
        })
    )
    assert.deepEqual(lines.map(JSON.parse), [
        { event: 'request-refused', address: VISITOR, endpoint: '/webhook', status: '403' }
    ])
})

for (const [name, target, status] of [
    ['a request that is let through', '/rest/login', 200],
    ['a visit without a session', '/rest/settings', 401]
]) {
    test(`${name} leaves no line`, async () => {
        const loaded = await load()
        assert.deepEqual(await record(() => send(loaded, refuse(status), { path: target })), [])
    })
}

for (const [name, account] of [
    ['a line break', `mallory\n{"event":"user-logged-in","account":"${ALICE}"}`],
    ['quotes', `mallory","event":"user-logged-in","account":"${ALICE}`],
    ['20,000 characters', 'm'.repeat(20000)],
    ['half a surrogate pair', 'mallory\ud83d'],
    ['a surrogate pair across the limit', `${'m'.repeat(FIELD_LIMIT - 1)}\u{1f600}`]
]) {
    test(`an account name with ${name} stays one well-formed line`, async () => {
        const loaded = await load()
        const lines = await record(() => send(loaded, wrongPassword, { body: { emailOrLdapLoginId: account } }))
        assert.equal(lines.length, 1)
        assert.match(lines[0], /^[\x20-\x7e]+\n$/)
        const line = JSON.parse(lines[0])
        assert.equal(line.event, 'user-login-failed')
        assert.ok(line.account.isWellFormed())
        assert.ok(line.account.length <= FIELD_LIMIT)
    })
}

test('an address line of 9,000 raw bytes 0xFF falls back to the address of the connection', async () => {
    const loaded = await load()
    const lines = await record(() =>
        send(loaded, wrongPassword, {
            headers: { 'x-forwarded-for': '\xff'.repeat(9000) },
            body: { emailOrLdapLoginId: ALICE }
        })
    )
    assert.equal(JSON.parse(lines[0]).address, '127.0.0.1')
})

test('the longest line n8n can cause fits into one Docker line', async () => {
    const { events } = await load()
    const long = '\uffff'.repeat(20000)
    const lines = await record(() =>
        events.emit('auth-request-rejected', {
            user: { email: long },
            method: long,
            endpoint: long,
            reason: long,
            statusCode: long
        })
    )
    assert.equal(lines.length, 1)
    assert.ok(Buffer.byteLength(lines[0]) < DOCKER_LINE_LIMIT)
})

test('a sign-in goes on when its line cannot be written', async () => {
    const loaded = await load()
    let status
    await record(
        async () => {
            status = await send(loaded, (events, _req, res) => {
                events.emit('user-logged-in', { user: { id: 'u-1', email: ALICE } })
                res.statusCode = 200
            })
        },
        () => {
            throw new Error(ALICE)
        }
    )
    assert.equal(status, 200)
    assert.equal(loaded.errors.length, 1)
    assert.ok(!loaded.errors[0].includes(ALICE))
})

test('a refused sign-in goes on when its line cannot be written', async () => {
    const loaded = await load()
    let status
    await record(
        async () => {
            status = await send(loaded, refuse(400), { body: { emailOrLdapLoginId: ALICE } })
        },
        () => {
            throw new Error(ALICE)
        }
    )
    assert.equal(status, 400)
    assert.equal(loaded.errors.length, 1)
})

for (const limit of ['', '0', 'many']) {
    test(`n8n does not start with the field limit '${limit}'`, async () => {
        await assert.rejects(load(limit), new RegExp(LIMIT_VARIABLE))
    })
}
