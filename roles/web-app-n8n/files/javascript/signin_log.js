/**
 * n8n EXTERNAL_HOOK_FILES script: prints one JSON line per sign-in attempt
 * and per account change to stdout.
 *
 * Parameters (environment):
 *   N8N_SIGNIN_LOG_FIELD_LIMIT: the most characters one field keeps.
 *
 * Fields of a line:
 *   event: the name of the n8n event, `request-refused` when n8n turns a
 *     credential down without an event of its own, or `second-factor-asked`
 *     when the password was right and n8n asks for the second factor.
 *   address: the visitor's address, absent outside a request.
 *   account: who acted or tried to sign in.
 *   target, role, method, endpoint, reason, status: as far as n8n names them.
 */

const { AsyncLocalStorage } = require('node:async_hooks');
const { createRequire } = require('node:module');
const { isIP } = require('node:net');

const ACCOUNT_FIELDS = new Map([
  ['/rest/login', 'emailOrLdapLoginId'],
  ['/oauth/token', 'client_id'],
  ['/oauth/revoke', 'client_id'],
  ['/mcp-oauth/token', 'client_id'],
  ['/mcp-oauth/revoke', 'client_id']
]);
const CREDENTIAL_ENDPOINTS = new Set([
  'form',
  'form-test',
  'form-waiting',
  'mcp',
  'mcp-server',
  'mcp-test',
  'webhook',
  'webhook-test',
  'webhook-waiting'
]);
const REFUSALS = new Set([401, 403]);

const nameOf = (user) => user?.email ?? user?.id;
const byUser = ({ user }) => ({ account: nameOf(user) });

const REPORTS = {
  'user-logged-in': ({ user, authenticationMethod }) => ({
    account: nameOf(user),
    role: user.role?.slug,
    method: authenticationMethod
  }),
  'user-login-failed': ({ userEmail, authenticationMethod, reasonCode }) => ({
    account: userEmail,
    method: authenticationMethod,
    reason: reasonCode
  }),
  'auth-request-rejected': ({ user, method, endpoint, reason, statusCode }) => ({
    account: nameOf(user),
    method,
    endpoint,
    reason,
    status: statusCode
  }),
  'service-account-login-succeeded': ({ serviceAccountId }) => ({ account: serviceAccountId }),
  'service-account-login-failed': ({ serviceAccountId, reason }) => ({ account: serviceAccountId, reason }),
  'user-invited': ({ user, targetUserId, inviteeRole }) => ({
    account: nameOf(user),
    target: targetUserId,
    role: inviteeRole
  }),
  'user-signed-up': byUser,
  'user-changed-role': ({ userId, targetUserId, targetUserNewRole }) => ({
    account: userId,
    target: targetUserId,
    role: targetUserNewRole
  }),
  'user-deleted': ({ user, targetUserId }) => ({ account: nameOf(user), target: targetUserId }),
  'user-updated': ({ user, fieldsChanged }) => ({ account: nameOf(user), target: fieldsChanged }),
  'user-mfa-enabled': byUser,
  'user-mfa-disabled': byUser,
  'public-api-key-created': byUser,
  'public-api-key-deleted': byUser,
  'public-api-key-rotated': byUser
};

function fieldLimit() {
  const limit = Number(process.env.N8N_SIGNIN_LOG_FIELD_LIMIT);
  if (!Number.isInteger(limit) || limit < 1) {
    throw new Error('N8N_SIGNIN_LOG_FIELD_LIMIT must be a positive whole number');
  }
  return limit;
}

const asciiOnly = (json) =>
  json.replace(/[\u007f-\uffff]/g, (char) => `\\u${char.charCodeAt(0).toString(16).padStart(4, '0')}`);

function formatLine(fields, limit) {
  const kept = Object.entries(fields)
    .filter(([, value]) => value !== undefined && value !== null)
    .map(([name, value]) => [name, String(value).slice(0, limit).toWellFormed()]);
  return asciiOnly(JSON.stringify(Object.fromEntries(kept)));
}

function visitorAddress(req) {
  return [req.ip, req.socket.remoteAddress].find((candidate) => isIP(candidate ?? ''));
}

function refusal(req, status) {
  const path = req.originalUrl.split('?', 1)[0].toLowerCase().replace(/\/$/, '');
  if (req.method === 'POST' && ACCOUNT_FIELDS.has(path) && status >= 400) {
    const account = req.body?.[ACCOUNT_FIELDS.get(path)];
    const asked = path === '/rest/login' && status === 401 && !req.body?.mfaCode && !req.body?.mfaRecoveryCode;
    return {
      event: asked ? 'second-factor-asked' : 'request-refused',
      account: typeof account === 'string' ? account : undefined,
      endpoint: path
    };
  }
  const [, segment] = path.split('/');
  if (CREDENTIAL_ENDPOINTS.has(segment) && REFUSALS.has(status)) {
    return { event: 'request-refused', endpoint: `/${segment}` };
  }
  return null;
}

module.exports = {
  n8n: {
    ready: [
      async function ({ app }) {
        const limit = fieldLimit();
        const n8nRequire = createRequire(require.resolve('n8n'));
        const container = n8nRequire('@n8n/di').Container;
        const events = container.get(n8nRequire('@n8n/backend-services').EventService);
        const logger = container.get(n8nRequire('@n8n/backend-common').Logger);
        const Layer = createRequire(n8nRequire.resolve('express'))('router/lib/layer');
        const requests = new AsyncLocalStorage();

        const guarded = (write) => {
          try {
            write();
          } catch (error) {
            logger.error(`A sign-in line is lost: ${error.name}`);
          }
        };

        const report = (event, fields, request) => {
          if (request) request.reported = true;
          process.stdout.write(`${formatLine({ event, address: request?.address, ...fields }, limit)}\n`);
        };

        for (const [event, describe] of Object.entries(REPORTS)) {
          events.prependListener(event, (payload) =>
            guarded(() => report(event, describe(payload), requests.getStore()))
          );
        }

        const watch = (req, res, next) => {
          const request = { address: visitorAddress(req), reported: false };
          res.once('close', () =>
            guarded(() => {
              const refused = request.reported ? null : refusal(req, res.statusCode);
              if (refused) report(refused.event, { ...refused, status: res.statusCode }, request);
            })
          );
          requests.run(request, next);
        };

        app.router.stack.unshift(new Layer('/', { strict: false, end: false }, watch));
      }
    ]
  }
};
