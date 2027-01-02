'use strict';

const {createHash, timingSafeEqual} = require('node:crypto');
const {readFileSync} = require('node:fs');
const {join} = require('node:path');
const {promisify} = require('node:util');

const LOCKED_EVENTS = new Set(['install', 'uninstall', 'saveSettings']);
const ADMINISTRATION = /^\/admin/i;
const PARENT_SEGMENT = /(?:^|\/|%2f)(?:\.|%2e){2}(?:\/|%2f|$)/i;
const SIGN_IN = 'sign-in';
const SIGN_IN_PAGE = readFileSync(join(__dirname, 'sign-in.html'), 'utf8');

const leases = new Map();
let config;
let leaseMs;

const decode = (header) => Buffer.from(header, 'latin1').toString('utf8');

const escapeHtml = (text) => text.replace(/[&<>"']/g, (char) => `&#${char.charCodeAt(0)};`);

const cameThroughGate = ({headers}) => {
  const sent = headers['x-infinito-sso-proxy'];
  if (!config.proxySecret || !sent) return false;
  const expected = Buffer.from(config.proxySecret);
  const received = Buffer.from(sent);
  return expected.length === received.length && timingSafeEqual(expected, received);
};

const gateUser = (req) => {
  const username = req.headers['x-forwarded-preferred-username'];
  const groups = req.headers['x-forwarded-groups'];
  if (!username || !groups || !cameThroughGate(req)) return null;
  return {
    username: decode(username),
    is_admin: groups.split(',').includes(config.administratorGroup),
    origin: 'gate',
  };
};

const isGuestPath = (path) => config.guestPaths.some((prefix) => path.startsWith(prefix));

const isRefusedAtGate = (req) => {
  if (!cameThroughGate(req)) return false;
  const user = gateUser(req);
  if (ADMINISTRATION.test(req.path)) return !user?.is_admin;
  return !user && !isGuestPath(req.path);
};

const isStale = (req, user) => {
  const current = gateUser(req);
  if (current) {
    return user.origin !== 'gate' ||
        user.username !== current.username ||
        user.is_admin !== current.is_admin;
  }
  return cameThroughGate(req) ? user.origin !== 'guest' : user.origin === 'gate';
};

const dropStaleUser = (req) => {
  if (!req.session.user || !isStale(req, req.session.user)) return false;
  delete req.session.user;
  return true;
};

const renewLeases = (sessionID) => {
  leases.forEach((lease, {request}) => {
    if (request.sessionID === sessionID) lease.refresh();
  });
};

const closeConnections = (sessionID, kept) => {
  leases.forEach((lease, connection) => {
    if (connection !== kept && connection.request.sessionID === sessionID) connection.close();
  });
};

const logoutLink = (req) => {
  if (req.session.user?.origin !== 'gate') return '';
  return `<a id="logout" href="${escapeHtml(config.logoutUrl)}">Log out</a>`;
};

exports.loadSettings = (hookName, {settings}) => {
  config = settings.ep_infinito_sso;
  leaseMs = 2 * settings.cookie.sessionRefreshInterval;
};

exports.preAuthorize = (hookName, {req}) => {
  const address = req.headers['x-real-ip'];
  if (address) req.headers['x-forwarded-for'] = address;
  if (dropStaleUser(req)) closeConnections(req.sessionID);
  if (PARENT_SEGMENT.test(req.path) || isRefusedAtGate(req)) return false;
  if (req.session.user) renewLeases(req.sessionID);
  return undefined;
};

exports.authenticate = (hookName, {req}) => {
  const user = gateUser(req);
  if (user) {
    req.session.user = user;
    return true;
  }
  if (isGuestPath(req.path) && (cameThroughGate(req) || !req.headers.authorization)) {
    req.session.user = {username: 'guest', is_admin: false, origin: 'guest'};
    return true;
  }
  return undefined;
};

exports.authnFailure = (hookName, {req, res}) => {
  const {accept, authorization} = req.headers;
  if (authorization || SIGN_IN in req.query || !accept?.includes('text/html')) return undefined;
  res.status(401).type('html').send(SIGN_IN_PAGE);
  return true;
};

const shortenSession = async({session, sessionID, sessionStore}) => {
  if (session.cookie.originalMaxAge <= leaseMs) return;
  await promisify(sessionStore.destroy).call(sessionStore, sessionID);
  session.cookie.maxAge = leaseMs;
};

exports.authorize = async (hookName, {req}) => {
  if (req.session.user.origin !== 'guest') return 'create';
  if (!isGuestPath(req.path)) return false;
  await shortenSession(req);
  return 'modify';
};

exports.getAuthorId = (hookName, context) => {
  if (context.user?.origin !== 'gate') return;
  context.dbKey = `gate:${createHash('sha256').update(context.user.username).digest('hex')}`;
};

exports.socketio = (hookName, {io}) => {
  const refresh = ({request, conn}, next) => {
    const address = request.headers['x-real-ip'];
    if (address) request.ip = address;
    if (dropStaleUser(request)) closeConnections(request.sessionID, conn);
    next();
  };
  const lock = (socket, next) => {
    socket.use(([event], proceed) => {
      if (!LOCKED_EVENTS.has(event)) proceed();
    });
    next();
  };
  io.use(refresh);
  io.of('/settings').use(refresh).use(lock);
  io.of('/pluginfw/installer').use(refresh).use(lock);
  io.engine.on('connection', (connection) => {
    leases.set(connection, setTimeout(() => connection.close(), leaseMs));
    connection.once('close', () => {
      clearTimeout(leases.get(connection));
      leases.delete(connection);
    });
  });
};

exports.import = (hookName, {fileEnding, ImportError}) => {
  if (fileEnding === '.etherpad') throw new ImportError('uploadFailed');
};

exports.handleMessage = (hookName, {message, socket: {request}}) => {
  const user = gateUser(request);
  if (!user) return;
  const sent = request.headers['x-forwarded-name'];
  const name = sent ? decode(sent) : user.username;
  if (message.type === 'CLIENT_READY') {
    message.userInfo = {...message.userInfo, name};
  }
  if (message.type === 'COLLABROOM' && message.data?.type === 'USERINFO_UPDATE') {
    message.data.userInfo = {...message.data.userInfo, name};
  }
};

exports.eejsBlock_editbarMenuRight = (hookName, args) => {
  const link = logoutLink(args.renderContext.req);
  if (link) args.content += `<li role="presentation">${link}</li>`;
};

exports.eejsBlock_userlist = (hookName, args) => {
  if (args.renderContext.req.session.user?.origin !== 'gate') return;
  args.content = args.content.replace('id="myusernameedit"', '$& data-infinito-sso-locked');
};

exports.eejsBlock_indexCustomStyles = (hookName, args) => {
  args.content += '</head><body>';
};

exports.eejsBlock_indexCustomScripts = (hookName, args) => {
  args.content += '</body>';
};

exports.eejsBlock_indexWrapper = (hookName, args) => {
  args.content += logoutLink(args.renderContext.req);
};
