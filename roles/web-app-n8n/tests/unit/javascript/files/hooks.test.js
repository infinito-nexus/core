const test = require('node:test')
const assert = require('node:assert/strict')
const path = require('node:path')
const Module = require('node:module')

const { ready } = require(path.resolve(__dirname, '../../../../../../roles/web-app-n8n/files/javascript/hooks.js')).n8n

const N8N = '/stub/n8n/dist/index.js'
const EXPRESS = '/stub/express/index.js'
const LOGGER = Symbol('Logger')
const AUTH_IDENTITIES = Symbol('AuthIdentityRepository')
const HEADER = 'Remote-Email'
const ALICE = 'alice@example.org'
const SECRET = 's3cr3t'
const STAMP_HEADER = 'x-infinito-sso-proxy'
const VERIFIED = { sub: 'kc-alice', email_verified: true }

class Layer {
    constructor(_route, _options, handle) {
        this.handle = handle
    }
}

function accessToken(claims) {
    return ['header', Buffer.from(JSON.stringify(claims)).toString('base64'), 'signature'].join('.')
}

function matches(record, where) {
    return Object.entries(where).every(([key, value]) =>
        key === 'role' ? record.role?.slug === value.slug : record[key] === value
    )
}

/**
 * @param {object[]} accounts the n8n users.
 * @param {object[]} identities the auth_identity rows.
 * @param {object} claims the claims of the forwarded access token.
 * @param {{secret: ?string, stamp: ?string, url: ?string}} proxy the proxy secret
 * of the container, the stamp the request carries (null leaves either out) and
 * the path it asks for.
 * Returns: the header names left behind the middlewares, the response, the next() calls, the account lookups and the users
 * the SSO middleware of hooks.js created (with the password it stored), linked
 * and issued a session cookie for one request.
 */
async function signIn(accounts, identities, claims, { secret = SECRET, stamp = SECRET, url = '/home/workflows' } = {}) {
    const effects = { lookups: 0, created: [], passwords: [], linked: [], cookies: [] }
    const users = {
        findOne: async ({ where }) => {
            effects.lookups += 1
            return accounts.find((account) => matches(account, where)) || null
        },
        createUserWithProject: async (data) => {
            effects.created.push(data.email)
            effects.passwords.push(data.password)
            return { user: { id: 'u-new', ...data } }
        },
        save: async () => {}
    }
    const authIdentities = {
        findOne: async ({ where }) => {
            effects.lookups += 1
            return identities.find((identity) => matches(identity, where)) || null
        },
        create: (row) => row,
        save: async (row) => {
            effects.linked.push(row)
        }
    }
    const services = new Map([
        [LOGGER, { info() {}, debug() {}, error() {} }],
        [AUTH_IDENTITIES, authIdentities]
    ])
    const modules = {
        '@n8n/di': { Container: { get: (token) => services.get(token) } },
        '@n8n/backend-common': { Logger: LOGGER },
        '@n8n/db': { AuthIdentityRepository: AUTH_IDENTITIES },
        'router/lib/layer': Layer,
        [path.resolve(path.dirname(N8N), 'auth/jwt')]: {
            issueCookie: (_res, user) => effects.cookies.push(user.id)
        }
    }
    const resolved = { n8n: N8N, express: EXPRESS }
    const stack = [{ name: 'cookieParser' }]
    const load = Module._load
    const resolveFilename = Module._resolveFilename
    Module._load = function (request, ...rest) {
        return Object.hasOwn(modules, request) ? modules[request] : load.call(this, request, ...rest)
    }
    Module._resolveFilename = function (request, ...rest) {
        return Object.hasOwn(resolved, request) ? resolved[request] : resolveFilename.call(this, request, ...rest)
    }
    process.env.N8N_FORWARD_AUTH_HEADER = HEADER
    process.env.N8N_SSO_OWNER_USERNAME = 'administrator'
    delete process.env.SSO_PROXY_SECRET
    if (secret !== null) process.env.SSO_PROXY_SECRET = secret
    try {
        await ready[0].call(
            { dbCollections: { User: users } },
            { app: { set() {}, router: { stack } } },
            { get: () => true }
        )
    } finally {
        Module._load = load
        Module._resolveFilename = resolveFilename
    }
    const res = { statusCode: undefined, end(body) { this.body = body } }
    const headers = {
        accept: 'text/html',
        [HEADER.toLowerCase()]: ALICE,
        'x-forwarded-user': ALICE,
        'x-forwarded-email': ALICE,
        'x-forwarded-groups': '/roles/web-app-n8n/administrator',
        'x-forwarded-preferred-username': 'alice',
        'x-forwarded-access-token': accessToken(claims)
    }
    if (stamp !== null) headers[STAMP_HEADER] = stamp
    const req = { url, cookies: {}, headers }
    let nexts = [[]]
    for (const { handle } of stack.filter((layer) => layer.handle)) {
        if (!nexts.length) break
        nexts = []
        await handle(req, res, (...args) => nexts.push(args))
    }
    return { res, nexts, headers: Object.keys(req.headers), ...effects }
}

for (const stamp of [null, '', 'guess', 's3cr3T']) {
    test(`an identity with the stamp ${JSON.stringify(stamp)} is an anonymous visitor`, async () => {
        const result = await signIn(
            [{ id: 'u-alice', email: ALICE, role: { slug: 'global:member' } }],
            [{ userId: 'u-alice', providerId: 'kc-alice', providerType: 'oidc' }],
            VERIFIED,
            { stamp }
        )
        assert.equal(result.res.statusCode, undefined)
        assert.deepEqual([result.lookups, result.created, result.linked, result.cookies], [0, [], [], []])
        assert.deepEqual([result.nexts, result.headers], [[[]], ['accept']])
    })
}

for (const [secret, stamp] of [['', ''], [null, null], [null, '']]) {
    test(`a container with the secret ${JSON.stringify(secret)} signs nobody in for the stamp ${JSON.stringify(stamp)}`, async () => {
        const result = await signIn([], [], VERIFIED, { secret, stamp })
        assert.deepEqual([result.lookups, result.created, result.linked, result.cookies], [0, [], [], []])
    })
}

for (const url of ['/home/workflows', '/webhook/any', '/webhook-test/any', '/form/any']) {
    test(`neither the secret nor the identity reaches the handlers of ${url}`, async () => {
        const { headers } = await signIn([], [], VERIFIED, { url })
        assert.deepEqual(headers, ['accept'])
        assert.equal(process.env.SSO_PROXY_SECRET, undefined)
    })
}

test('an email address another n8n account holds is refused with 409 and links nothing', async () => {
    const result = await signIn([{ id: 'u-bob', email: ALICE, role: { slug: 'global:member' } }], [], VERIFIED)
    assert.equal(result.res.statusCode, 409)
    assert.deepEqual([result.nexts, result.created, result.linked, result.cookies], [[], [], [], []])
})

for (const [name, claims] of [
    ['an unverified email', { sub: 'kc-alice', email_verified: false }],
    ['a token without email_verified', { sub: 'kc-alice' }],
    ['a token without a subject', { email_verified: true }]
]) {
    test(`${name} is refused with 403 before any account lookup`, async () => {
        const result = await signIn(
            [{ id: 'u-alice', email: ALICE, role: { slug: 'global:member' } }],
            [{ userId: 'u-alice', providerId: 'kc-alice', providerType: 'oidc' }],
            claims
        )
        assert.equal(result.res.statusCode, 403)
        assert.deepEqual(
            [result.lookups, result.nexts, result.created, result.linked, result.cookies],
            [0, [], [], [], []]
        )
    })
}

test('a free email address provisions and links a new account', async () => {
    const result = await signIn([], [], VERIFIED)
    assert.equal(result.res.statusCode, undefined)
    assert.deepEqual(result.nexts, [[]])
    assert.deepEqual(result.created, [ALICE])
    assert.deepEqual(result.linked, [{ userId: 'u-new', providerId: 'kc-alice', providerType: 'oidc' }])
    assert.deepEqual(result.cookies, ['u-new'])
})

test('a new account stores a text no password can match', async () => {
    const { passwords } = await signIn([], [], VERIFIED)
    assert.equal(passwords.length, 1)
    assert.doesNotMatch(passwords[0], /^\$2[aby]\$/)
})

test('the account bound to the subject signs in although another account holds the address', async () => {
    const result = await signIn(
        [
            { id: 'u-bob', email: ALICE, role: { slug: 'global:member' } },
            { id: 'u-alice', email: 'alice@old.example.org', role: { slug: 'global:member' } }
        ],
        [{ userId: 'u-alice', providerId: 'kc-alice', providerType: 'oidc' }],
        VERIFIED
    )
    assert.equal(result.res.statusCode, undefined)
    assert.deepEqual([result.created, result.linked, result.cookies], [[], [], ['u-alice']])
})
