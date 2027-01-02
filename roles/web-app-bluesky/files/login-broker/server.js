/*
 * Bluesky login-broker.
 *
 * Architecture (variant A+, web-app-bluesky):
 *
 *     Browser
 *       │
 *       │  https://web.bluesky.<DOMAIN>/...
 *       ▼
 *     nginx (front-proxy)
 *       │
 *       ▼
 *     oauth2-proxy ── (Keycloak OIDC) ──► Keycloak realm
 *       │
 *       │  forward + X-Forwarded-Preferred-Username / X-Forwarded-Email
 *       ▼
 *     login-broker (this process)
 *       │
 *       │  - Auto-provision PDS account on first visit
 *       │    via com.atproto.server.createAccount
 *       │  - Encrypt the synthesised app-password with AES-256-GCM
 *       │    and store it as a Keycloak user attribute
 *       │  - Decrypt the password, call createSession against the PDS
 *       │  - Render an HTML handoff page that drops the resulting
 *       │    session JWTs into localStorage["BSKY_STORAGE"] and
 *       │    redirects to "/" (the social-app)
 *       ▼
 *     social-app  (the official @bluesky-social/social-app web UI)
 *
 * The encrypted app-password never leaves the broker as cleartext
 * over the wire; the synthesised password lives encrypted-at-rest in
 * Keycloak and is only decrypted in-process when needed for a
 * createSession call. This is the scope of the encryption hardening
 * agreed in the autonomous iteration with the operator (no plaintext
 * in Keycloak).
 *
 * Future hardening (out-of-scope for this iteration, tracked in the
 * doc 013 "Future Hardening" section): rotating the encryption key,
 * moving the app-password into an external secrets store, and
 * registering a Keycloak event-listener SPI so the encrypted
 * attribute also lives on the user record in case the broker is
 * down.
 */

"use strict";

const http = require("node:http");
const https = require("node:https");
const crypto = require("node:crypto");
const { URL } = require("node:url");
const {
  CHOSEN_LABEL_PATTERN,
  PDS_HANDLE_LABEL_MAX,
  PDS_HANDLE_LABEL_MIN,
  RESERVED_PREFIX,
  chosenLabelError,
  deriveLabel,
  fitsPds,
  prefixedLabel,
  suggestLabel
} = require("./handle");
const { logSafe } = require("./log");
const { t } = require("./messages");
const { openStore } = require("./store");

// --- Configuration --------------------------------------------------

const CONFIG = {
  listenPort: parseInt(process.env.BROKER_PORT, 10),
  socialAppUrl: requireEnv("SOCIAL_APP_URL"),
  pdsUrl: requireEnv("PDS_URL"),
  // nocheck: env-default  falls through to a required lookup, not to a literal
  pdsInternalUrl: process.env.PDS_INTERNAL_URL || requireEnv("PDS_URL"),
  pdsHandleDomain: requireEnv("PDS_HANDLE_DOMAIN"),
  pdsAdminPassword: requireEnv("PDS_ADMIN_PASSWORD"),
  encryptionKey: decodeKey(requireEnv("BLUESKY_BRIDGE_ENCRYPTION_KEY")),
  // nocheck: env-default  the broker owns its own cookie, no role renders it
  handoffCookieName: process.env.HANDOFF_COOKIE_NAME || "bsky_handoff_done",
  // nocheck: env-default  the broker owns its own cookie, no role renders it
  handoffCookieMaxAgeSec: parseInt(process.env.HANDOFF_COOKIE_MAX_AGE || "3300", 10),
  insecureTls: (process.env.INSECURE_TLS || "").toLowerCase() === "true",
  siteTitle: requireEnv("SITE_TITLE"),
  nameClaim: requireEnv("OIDC_NAME_CLAIM"),
  storePath: requireEnv("BROKER_STORE_PATH"),
  logoutPath: "/sso/logout",
  chooseHandlePath: "/sso/handle",
  handleTokenTtlSec: 3600
};

const PROFILE_COLLECTION = "app.bsky.actor.profile";
const DISPLAY_NAME_MAX_GRAPHEMES = 64;

function requireEnv(name) {
  const value = process.env[name];
  if (!value) {
    throw new Error(`Missing required env: ${name}`);
  }
  return value;
}

function decodeKey(value) {
  // Accept the project-canonical `base64:<...>` prefix (algorithm
  // `base64_prefixed_32` in meta/secrets.yml) so the same vaulted
  // value flows through the env without further mangling.
  let b64 = value || "";
  if (b64.startsWith("base64:")) b64 = b64.slice(7);
  const buf = Buffer.from(b64, "base64");
  if (buf.length !== 32) {
    throw new Error(`BLUESKY_BRIDGE_ENCRYPTION_KEY must decode to 32 bytes, got ${buf.length}`);
  }
  return buf;
}

// --- AES-256-GCM helpers --------------------------------------------

function encrypt(plaintext) {
  const nonce = crypto.randomBytes(12);
  const cipher = crypto.createCipheriv("aes-256-gcm", CONFIG.encryptionKey, nonce);
  const ct = Buffer.concat([cipher.update(plaintext, "utf8"), cipher.final()]);
  const tag = cipher.getAuthTag();
  return Buffer.concat([nonce, ct, tag]).toString("base64");
}

function decrypt(b64) {
  const blob = Buffer.from(b64, "base64");
  if (blob.length < 12 + 16) {
    throw new Error("ciphertext too short");
  }
  const nonce = blob.subarray(0, 12);
  const tag = blob.subarray(blob.length - 16);
  const ct = blob.subarray(12, blob.length - 16);
  const decipher = crypto.createDecipheriv("aes-256-gcm", CONFIG.encryptionKey, nonce);
  decipher.setAuthTag(tag);
  return Buffer.concat([decipher.update(ct), decipher.final()]).toString("utf8");
}

const handleTokenKey = crypto.createHmac("sha256", CONFIG.encryptionKey).update("handle-form-token").digest();

function handleTokenMac(kcUsername, issuedAt) {
  return crypto.createHmac("sha256", handleTokenKey).update(`${kcUsername}\n${issuedAt}`).digest("base64url");
}

function issueHandleToken(kcUsername) {
  const issuedAt = Math.floor(Date.now() / 1000);
  return `${issuedAt}.${handleTokenMac(kcUsername, issuedAt)}`;
}

function handleTokenValid(token, kcUsername) {
  const match = /^(\d{1,12})\.([A-Za-z0-9_-]+)$/.exec(String(token || ""));
  if (!match) return false;
  if (Math.abs(Math.floor(Date.now() / 1000) - Number(match[1])) > CONFIG.handleTokenTtlSec) return false;
  const expected = Buffer.from(handleTokenMac(kcUsername, match[1]));
  const given = Buffer.from(match[2]);
  return given.length === expected.length && crypto.timingSafeEqual(given, expected);
}

// --- HTTP helpers ---------------------------------------------------

function fetchJson(method, urlString, opts = {}) {
  return new Promise((resolve, reject) => {
    const u = new URL(urlString);
    const isHttps = u.protocol === "https:";
    const lib = isHttps ? https : http;
    const headers = Object.assign({ "Accept": "application/json" }, opts.headers || {});
    let body = opts.body;
    if (body && typeof body !== "string" && !(body instanceof Buffer)) {
      body = JSON.stringify(body);
      headers["Content-Type"] = headers["Content-Type"] || "application/json";
    }
    if (body) {
      headers["Content-Length"] = Buffer.byteLength(body);
    }
    const req = lib.request({
      method,
      hostname: u.hostname,
      port: u.port || (isHttps ? 443 : 80),
      path: u.pathname + u.search,
      headers,
      rejectUnauthorized: !CONFIG.insecureTls
    }, (res) => {
      const chunks = [];
      res.on("data", (c) => chunks.push(c));
      res.on("end", () => {
        const buf = Buffer.concat(chunks);
        const ct = (res.headers["content-type"] || "").split(";")[0].trim();
        let parsed = null;
        if (buf.length > 0 && ct === "application/json") {
          try { parsed = JSON.parse(buf.toString("utf8")); } catch { /* tolerate */ }
        }
        resolve({ status: res.statusCode || 0, body: parsed, raw: buf.toString("utf8") });
      });
    });
    req.on("error", reject);
    if (body) req.write(body);
    req.end();
  });
}

// --- PDS client -----------------------------------------------------

async function pdsCreateAccount({ handle, email, password }) {
  const url = `${CONFIG.pdsInternalUrl}/xrpc/com.atproto.server.createAccount`;
  const inviteCode = await pdsAdminMintInviteCode();
  const res = await fetchJson("POST", url, { body: { handle, email, password, inviteCode } });
  if (res.status < 200 || res.status >= 300) {
    const err = new Error(`PDS createAccount failed: status=${res.status} body=${res.raw}`);
    err.pdsStatus = res.status;
    err.pdsBody = res.body;
    throw err;
  }
  return res.body;
}

async function pdsCreateSession({ identifier, password }) {
  const url = `${CONFIG.pdsInternalUrl}/xrpc/com.atproto.server.createSession`;
  const res = await fetchJson("POST", url, { body: { identifier, password } });
  if (res.status < 200 || res.status >= 300) {
    const err = new Error(`PDS createSession failed: status=${res.status} body=${res.raw}`);
    err.pdsStatus = res.status;
    err.pdsBody = res.body;
    throw err;
  }
  return res.body;
}

async function pdsAdminPost(nsid, body) {
  const auth = Buffer.from(`admin:${CONFIG.pdsAdminPassword}`).toString("base64");
  const res = await fetchJson("POST", `${CONFIG.pdsInternalUrl}/xrpc/${nsid}`, {
    headers: { Authorization: `Basic ${auth}` },
    body
  });
  if (res.status < 200 || res.status >= 300) {
    throw new Error(`PDS admin ${nsid} failed: status=${res.status} body=${res.raw}`);
  }
  return res.body;
}

async function pdsAdminUpdatePassword(did, newPassword) {
  await pdsAdminPost("com.atproto.admin.updateAccountPassword", { did, password: newPassword });
}

async function pdsAdminMintInviteCode() {
  const { code } = await pdsAdminPost("com.atproto.server.createInviteCode", { useCount: 1 });
  return code;
}

// --- High-level orchestration --------------------------------------

const store = openStore(CONFIG.storePath);

class HandleChoiceRequired extends Error {}
class HandleHeldByAnother extends Error {}

function pdsMessageIncludes(err, text) {
  return Boolean(
    err.pdsBody && typeof err.pdsBody.message === "string" && err.pdsBody.message.includes(text)
  );
}

function accountEmail(kcUsername, kcEmail) {
  return kcEmail || `${kcUsername}@bridge.local`;
}

async function createAccountWithLabel({ label, kcUsername, kcEmail, password, recoverTaken }) {
  const handle = `${label}.${CONFIG.pdsHandleDomain}`;
  const intent = { handle, did: null, appPasswordEnc: encrypt(password) };
  store.set(kcUsername, intent);
  try {
    const { did } = await pdsCreateAccount({ handle, email: accountEmail(kcUsername, kcEmail), password });
    return recordAccount(kcUsername, intent, did);
  } catch (err) {
    if (err.pdsStatus >= 400 && err.pdsStatus < 500) store.delete(kcUsername);
    if (!recoverTaken || !pdsMessageIncludes(err, "Handle already taken")) throw err;
    const did = store.ownerOf(handle) ? null : await openedAccount(handle, CONFIG.pdsAdminPassword);
    if (did === null) throw new HandleHeldByAnother(`the PDS account ${handle} belongs to somebody else`);
    const adopted = recordAccount(kcUsername, intent, did);
    await pdsAdminUpdatePassword(did, password);
    return adopted;
  }
}

function recordAccount(kcUsername, intent, did) {
  const entry = Object.assign({}, intent, { did });
  store.set(kcUsername, entry);
  return entry;
}

/**
 * @param {string} handle handle an account may hold
 * @param {string} password password that proves whose account it is
 * @returns {Promise<string|null>} its DID, null when the password opens no account under the handle
 */
async function openedAccount(handle, password) {
  try {
    const { did } = await pdsCreateSession({ identifier: handle, password });
    return did;
  } catch (err) {
    if (!pdsMessageIncludes(err, "Invalid identifier or password")) throw err;
    return null;
  }
}

/**
 * @param {string} kcUsername Keycloak username
 * @returns {Promise<object|null>} the entry of an account the PDS made before the broker could record it
 */
async function interruptedAccount(kcUsername) {
  const intent = store.get(kcUsername);
  const password = intent ? storedPassword(intent) : null;
  if (password === null) return null;
  const did = await openedAccount(intent.handle, password);
  return did === null ? null : recordAccount(kcUsername, intent, did);
}

async function provisionAccount({ kcUsername, kcEmail, chosenLabel }) {
  const interrupted = await interruptedAccount(kcUsername);
  if (interrupted) return interrupted;
  const password = crypto.randomBytes(18).toString("base64url");
  const request = { kcUsername, kcEmail, password };
  if (chosenLabel) {
    return createAccountWithLabel(Object.assign({ label: chosenLabel, recoverTaken: false }, request));
  }
  const label = deriveLabel(kcUsername);
  if (!fitsPds(label)) throw new HandleChoiceRequired();
  try {
    return await createAccountWithLabel(Object.assign({ label, recoverTaken: true }, request));
  } catch (err) {
    if (!pdsMessageIncludes(err, "Reserved handle")) throw err;
    const reservedLabel = prefixedLabel(label);
    if (!fitsPds(reservedLabel)) throw new HandleChoiceRequired();
    return createAccountWithLabel(Object.assign({ label: reservedLabel, recoverTaken: true }, request));
  }
}

const provisioning = new Map();

function provisionOnce(request) {
  const pending = provisioning.get(request.kcUsername);
  if (pending) return pending;
  const run = provisionAccount(request).finally(() => provisioning.delete(request.kcUsername));
  provisioning.set(request.kcUsername, run);
  return run;
}

function sessionFor(entry) {
  return pdsCreateSession({ identifier: entry.did, password: decrypt(entry.appPasswordEnc) });
}

function storedPassword(entry) {
  try {
    return decrypt(entry.appPasswordEnc);
  } catch {
    return null;
  }
}

async function storedSession(kcUsername, entry) {
  const stored = storedPassword(entry);
  if (stored === null) {
    console.log(`[broker] stored app-password of ${logSafe(kcUsername)} does not decrypt with the current key → reset by DID`);
  } else {
    try {
      return await pdsCreateSession({ identifier: entry.did, password: stored });
    } catch (err) {
      if (!pdsMessageIncludes(err, "Invalid identifier or password")) throw err;
    }
  }
  const password = crypto.randomBytes(18).toString("base64url");
  await pdsAdminUpdatePassword(entry.did, password);
  const repaired = Object.assign({}, entry, { appPasswordEnc: encrypt(password) });
  try {
    const session = await sessionFor(repaired);
    store.set(kcUsername, repaired);
    return session;
  } catch (err) {
    if (!pdsMessageIncludes(err, "Invalid identifier or password")) throw err;
    store.delete(kcUsername);
    return null;
  }
}

async function ensurePdsSession({ kcUsername, kcEmail, chosenLabel }) {
  let entry = provisioning.has(kcUsername) ? null : store.get(kcUsername);
  let session = entry && entry.did ? await storedSession(kcUsername, entry) : null;
  if (!session) {
    entry = await provisionOnce({ kcUsername, kcEmail, chosenLabel });
    session = await sessionFor(entry);
  }
  return {
    service: CONFIG.pdsUrl,
    did: session.did || entry.did,
    handle: session.handle || entry.handle,
    email: accountEmail(kcUsername, kcEmail),
    emailConfirmed: true,
    accessJwt: session.accessJwt,
    refreshJwt: session.refreshJwt
  };
}

function tokenClaims(token) {
  const parts = String(token || "").split(".");
  if (parts.length !== 3) return {};
  try {
    const claims = JSON.parse(Buffer.from(parts[1], "base64url").toString("utf8"));
    return claims && typeof claims === "object" ? claims : {};
  } catch {
    return {};
  }
}

function displayNameFromRequest(req) {
  const claims = tokenClaims(req.headers["x-forwarded-access-token"]);
  const name = String(claims[CONFIG.nameClaim] || "").trim();
  return Array.from(name).slice(0, DISPLAY_NAME_MAX_GRAPHEMES).join("");
}

async function syncProfileDisplayName(session, displayName) {
  if (!displayName) return false;
  const query = `repo=${encodeURIComponent(session.did)}&collection=${PROFILE_COLLECTION}&rkey=self`;
  const current = await fetchJson("GET", `${CONFIG.pdsInternalUrl}/xrpc/com.atproto.repo.getRecord?${query}`);
  const exists = current.status === 200 && current.body && current.body.value;
  if (!exists && !(current.body && current.body.error === "RecordNotFound")) {
    throw new Error(`PDS getRecord failed: status=${current.status} body=${current.raw}`);
  }
  const record = exists ? current.body.value : { $type: PROFILE_COLLECTION };
  if (record.displayName === displayName) return false;
  const body = {
    repo: session.did,
    collection: PROFILE_COLLECTION,
    rkey: "self",
    record: Object.assign({}, record, { $type: PROFILE_COLLECTION, displayName })
  };
  if (exists) body.swapRecord = current.body.cid;
  const res = await fetchJson("POST", `${CONFIG.pdsInternalUrl}/xrpc/com.atproto.repo.putRecord`, {
    headers: { Authorization: `Bearer ${session.accessJwt}` },
    body
  });
  if (res.status < 200 || res.status >= 300) {
    throw new Error(`PDS putRecord failed: status=${res.status} body=${res.raw}`);
  }
  return true;
}

// --- HTTP server ----------------------------------------------------

function escapeHtml(v) {
  return String(v)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function parseCookies(req) {
  const out = Object.create(null);
  const header = req.headers["cookie"];
  if (!header) return out;
  for (const part of header.split(";")) {
    const i = part.indexOf("=");
    if (i < 0) continue;
    const key = part.slice(0, i).trim();
    if (key === "__proto__" || key === "prototype" || key === "constructor") continue;
    out[key] = decodeURIComponent(part.slice(i + 1).trim());
  }
  return out;
}

// Build a schema-compliant social-app storage payload (matches
// `bluesky-social/social-app@1.121.0` `state/persisted/schema.ts`
// defaults). Without ALL required keys present, social-app's
// `tryParse()` call uses zod `safeParse()` which returns failure
// and the persistence layer DROPS the entire stored value — the
// session never sticks. The `defaults` object below mirrors the
// upstream `defaults` constant verbatim plus our session.
function buildBskyStorage(session) {
  return {
    colorMode: "system",
    darkTheme: "dim",
    session: {
      accounts: [Object.assign({}, session, { active: true })],
      currentAccount: Object.assign({}, session, { active: true })
    },
    reminders: {},
    languagePrefs: {
      primaryLanguage: "en",
      contentLanguages: ["en"],
      postLanguage: "en",
      postLanguageHistory: ["en", "ja", "pt", "de"],
      appLanguage: "en"
    },
    requireAltTextEnabled: false,
    largeAltBadgeEnabled: false,
    externalEmbeds: {},
    mutedThreads: [],
    invites: { copiedInvites: [] },
    onboarding: { step: "Home" },
    hiddenPosts: [],
    pdsAddressHistory: [],
    disableHaptics: false,
    disableAutoplay: false,
    kawaii: false,
    hasCheckedForStarterPack: false,
    subtitlesEnabled: true,
    trendingDisabled: false,
    trendingVideoDisabled: false
  };
}

function renderHandoff(session, redirectTo) {
  const storageJson = JSON.stringify(buildBskyStorage(session));
  const safeRedirect = JSON.stringify(redirectTo || "/");
  return `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<title>${escapeHtml(CONFIG.siteTitle)} SSO handoff</title>
<meta name="referrer" content="no-referrer" />
<style>body{font-family:sans-serif;background:var(--design-surface-1);color:var(--design-text);margin:0;padding:2em;text-align:center}</style>
</head>
<body>
<p id="status">Signing you in to ${escapeHtml(CONFIG.siteTitle)}…</p>
<script>
(function(){
  try {
    var storage = ${storageJson};
    localStorage.setItem("BSKY_STORAGE", JSON.stringify(storage));
    document.cookie = ${JSON.stringify(CONFIG.handoffCookieName)} + "=1; Path=/; Max-Age=" + ${JSON.stringify(CONFIG.handoffCookieMaxAgeSec)} + "; SameSite=Lax";
    window.location.replace(${safeRedirect});
  } catch (e) {
    document.getElementById("status").textContent = "SSO handoff error: " + (e && e.message ? e.message : e);
  }
})();
</script>
<noscript>This SSO handoff requires JavaScript.</noscript>
</body>
</html>`;
}

const HANDLE_FORM_CSS = `*,*::before,*::after{box-sizing:border-box}
body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;padding:var(--design-space-4);background:var(--design-surface-1);color:var(--design-text);font-family:var(--design-font);line-height:1.5}
.card{width:100%;max-width:28rem;padding:var(--design-space-6);background:var(--design-surface-2);border:1px solid var(--design-border);border-radius:var(--design-radius-lg);box-shadow:var(--design-shadow-2)}
h1{margin:0 0 var(--design-space-3);font-size:1.5rem;line-height:1.25}
p{margin:0 0 var(--design-space-4)}
.muted{color:var(--design-text-muted);font-size:.875rem}
label{display:block;margin-bottom:var(--design-space-2);font-weight:600}
input{display:block;width:100%;margin-bottom:var(--design-space-2);padding:var(--design-space-2) var(--design-space-3);font:inherit}
input[aria-invalid="true"]{border-color:var(--design-danger)}
output{display:block;font-weight:600;overflow-wrap:anywhere;color:var(--design-text)}
output.invalid{color:var(--design-text-muted)}
.error{padding:var(--design-space-3);border:1px solid var(--design-danger-border);border-radius:var(--design-radius);background:var(--design-danger-subtle);color:var(--design-danger)}
button{width:100%;padding:var(--design-space-3);font:inherit;font-weight:600;background:var(--design-primary);color:var(--design-on-primary);border:1px solid var(--design-primary);border-radius:var(--design-radius);cursor:pointer}
button:hover{background:var(--design-primary-hover)}
button:active{background:var(--design-primary-active)}
@media (max-width:30rem){body{padding:var(--design-space-2)}.card{padding:var(--design-space-4)}}`;

const HANDLE_FORM_SCRIPT = `(function(){
  var input = document.getElementById("handle");
  var preview = document.getElementById("handle-preview");
  function update(){
    preview.textContent = "@" + input.value + preview.dataset.suffix;
    preview.classList.toggle("invalid", !input.validity.valid);
  }
  input.addEventListener("input", update);
  update();
})();`;

function renderHandleForm({ kcUsername, error, value }) {
  const site = CONFIG.siteTitle;
  const suffix = `.${CONFIG.pdsHandleDomain}`;
  const hint = t("handle_hint", { min: PDS_HANDLE_LABEL_MIN, max: PDS_HANDLE_LABEL_MAX, prefix: RESERVED_PREFIX });
  const errorHtml = error ? `<p id="handle-error" class="error" role="alert">${escapeHtml(error)}</p>` : "";
  const describedBy = error ? "handle-hint handle-preview handle-error" : "handle-hint handle-preview";
  return `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<meta name="color-scheme" content="light dark" />
<meta name="referrer" content="same-origin" />
<title>${escapeHtml(t("handle_title", { site }))}</title>
<style>${HANDLE_FORM_CSS}</style>
</head>
<body>
<main class="card">
<h1>${escapeHtml(t("handle_title", { site }))}</h1>
<p>${escapeHtml(t("handle_intro", { site, max: PDS_HANDLE_LABEL_MAX }))}</p>
${errorHtml}
<form method="post" action="${CONFIG.chooseHandlePath}">
<input type="hidden" name="token" value="${escapeHtml(issueHandleToken(kcUsername))}" />
<label for="handle">${escapeHtml(t("handle_label"))}</label>
<input id="handle" name="handle" type="text" value="${escapeHtml(value)}" required minlength="${PDS_HANDLE_LABEL_MIN}" maxlength="${PDS_HANDLE_LABEL_MAX}" pattern="${escapeHtml(CHOSEN_LABEL_PATTERN)}" title="${escapeHtml(hint)}" autocomplete="off" autocapitalize="none" spellcheck="false" aria-describedby="${describedBy}"${error ? ' aria-invalid="true"' : ""} autofocus />
<p id="handle-hint" class="muted">${escapeHtml(hint)}</p>
<p class="muted">${escapeHtml(t("handle_preview"))}
<output id="handle-preview" for="handle" data-suffix="${escapeHtml(suffix)}">@${escapeHtml(value)}${escapeHtml(suffix)}</output></p>
<button type="submit">${escapeHtml(t("handle_submit"))}</button>
</form>
</main>
<script>${HANDLE_FORM_SCRIPT}</script>
</body>
</html>`;
}

function readBody(req, limitBytes) {
  return new Promise((resolve, reject) => {
    const chunks = [];
    let size = 0;
    req.on("data", (chunk) => {
      size += chunk.length;
      if (size > limitBytes) {
        reject(new Error("request body too large"));
        req.destroy();
        return;
      }
      chunks.push(chunk);
    });
    req.on("end", () => resolve(Buffer.concat(chunks).toString("utf8")));
    req.on("error", reject);
  });
}

function foreignOrigin(req) {
  const origin = req.headers["origin"];
  // Origin: null comes from a no-referrer page or a sandboxed frame and names no host; the token decides then.
  if (!origin || origin === "null") return false;
  const host = (req.headers["x-forwarded-host"] || req.headers["host"] || "").toString().split(",")[0].trim();
  try {
    return new URL(origin).hostname !== new URL(`http://${host}`).hostname;
  } catch {
    return true;
  }
}

function endHtml(res, status, html) {
  res.writeHead(status, {
    "Content-Type": "text/html; charset=utf-8",
    "Cache-Control": "no-store"
  });
  res.end(html);
}

function endText(res, status, text, headers = {}) {
  res.writeHead(status, Object.assign({ "Content-Type": "text/plain; charset=utf-8", "Cache-Control": "no-store" }, headers));
  res.end(text);
}

function proxyToSocialApp(req, res) {
  const upstream = new URL(CONFIG.socialAppUrl);
  const isHttps = upstream.protocol === "https:";
  const lib = isHttps ? https : http;
  const headers = Object.assign({}, req.headers);
  headers.host = upstream.host;
  delete headers["x-forwarded-access-token"];
  const upstreamReq = lib.request({
    method: req.method,
    hostname: upstream.hostname,
    port: upstream.port || (isHttps ? 443 : 80),
    path: req.url,
    headers,
    rejectUnauthorized: !CONFIG.insecureTls
  }, (upstreamRes) => {
    res.writeHead(upstreamRes.statusCode || 502, upstreamRes.headers);
    upstreamRes.pipe(res);
  });
  upstreamReq.on("error", (err) => {
    endText(res, 502, `social-app upstream error: ${escapeHtml(err.message)}`);
  });
  req.pipe(upstreamReq);
}

const server = http.createServer(async (req, res) => {
  const reqId = Math.random().toString(36).slice(2, 8);
  const reqStart = Date.now();
  console.log(`[broker:${reqId}] ${logSafe(req.method)} ${logSafe(req.url)} from=${logSafe(req.headers["x-forwarded-for"] || "?")} fwd-user=${logSafe(req.headers["x-forwarded-preferred-username"] || "-")}`);
  try {
    const requestUrl = new URL(req.url, "http://internal");
    const path = requestUrl.pathname;

    if (path === "/healthz") {
      endText(res, 200, "ok");
      return;
    }
    if (path === CONFIG.logoutPath) {
      // Clear our handoff cookie and forward to oauth2-proxy sign_out
      // which itself bounces to the OIDC end-session endpoint.
      res.writeHead(302, {
        "Set-Cookie": `${CONFIG.handoffCookieName}=; Path=/; Max-Age=0; SameSite=Lax`,
        "Location": "/oauth2/sign_out"
      });
      res.end();
      return;
    }

    const cookies = parseCookies(req);
    if (cookies[CONFIG.handoffCookieName] === "1") {
      console.log(`[broker:${reqId}] handoff cookie present → proxying to social-app (${Date.now() - reqStart}ms)`);
      proxyToSocialApp(req, res);
      return;
    }

    // Need a fresh handoff. The OIDC identity comes from oauth2-proxy
    // forwarded headers — without them the broker cannot proceed and
    // the request is rejected.
    const kcUsername = (req.headers["x-forwarded-preferred-username"] || "").toString();
    const kcEmail = (req.headers["x-forwarded-email"] || "").toString();
    if (!kcUsername) {
      console.log(`[broker:${reqId}] missing X-Forwarded-Preferred-Username → 401 (${Date.now() - reqStart}ms)`);
      endHtml(res, 401, `<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"/><title>${escapeHtml(CONFIG.siteTitle)} login required</title></head><body><p>Missing X-Forwarded-Preferred-Username from oauth2-proxy. Refusing handoff.</p></body></html>`);
      return;
    }

    if (path === CONFIG.chooseHandlePath && req.method === "POST") {
      if (foreignOrigin(req)) {
        endText(res, 403, t("handle_refused"));
        return;
      }
      const form = new URLSearchParams(await readBody(req, 1024));
      const chosenLabel = (form.get("handle") || "").trim();
      if (!handleTokenValid(form.get("token"), kcUsername)) {
        console.log(`[broker:${reqId}] handle form token missing, foreign or expired → 403 (${Date.now() - reqStart}ms)`);
        endHtml(res, 403, renderHandleForm({ kcUsername, error: t("handle_expired"), value: chosenLabel }));
        return;
      }
      const error = chosenLabelError(chosenLabel);
      if (error) {
        endHtml(res, 400, renderHandleForm({ kcUsername, error, value: chosenLabel }));
        return;
      }
      let chosenSession;
      try {
        chosenSession = await ensurePdsSession({ kcUsername, kcEmail, chosenLabel });
      } catch (err) {
        if (!pdsMessageIncludes(err, "Handle already taken")) throw err;
        endHtml(res, 409, renderHandleForm({ kcUsername, error: t("handle_taken"), value: chosenLabel }));
        return;
      }
      console.log(`[broker:${reqId}] chosen handle ${logSafe(chosenSession.handle)} ready (${Date.now() - reqStart}ms)`);
      const chosenProfileChanged = await syncProfileDisplayName(chosenSession, displayNameFromRequest(req));
      console.log(`[broker:${reqId}] profile displayName ${chosenProfileChanged ? "updated" : "unchanged"} (${Date.now() - reqStart}ms)`);
      endHtml(res, 200, renderHandoff(chosenSession, "/"));
      return;
    }

    let session;
    try {
      session = await ensurePdsSession({ kcUsername, kcEmail });
    } catch (err) {
      if (!(err instanceof HandleChoiceRequired)) throw err;
      console.log(`[broker:${reqId}] username too long for a handle → handle form (${Date.now() - reqStart}ms)`);
      endHtml(res, 200, renderHandleForm({ kcUsername, error: null, value: suggestLabel(kcUsername, kcEmail.split("@")[0]) }));
      return;
    }
    console.log(`[broker:${reqId}] PDS session ready did=${logSafe(session.did)} handle=${logSafe(session.handle)} hasAccessJwt=${!!session.accessJwt} (${Date.now() - reqStart}ms)`);
    const profileChanged = await syncProfileDisplayName(session, displayNameFromRequest(req));
    console.log(`[broker:${reqId}] profile displayName ${profileChanged ? "updated" : "unchanged"} (${Date.now() - reqStart}ms)`);
    const html = renderHandoff(session, requestUrl.pathname.replace(/^\/+/, "/") + (requestUrl.search || ""));
    endHtml(res, 200, html);
    console.log(`[broker:${reqId}] handoff HTML sent (${Date.now() - reqStart}ms)`);
  } catch (err) {
    console.error(`[broker:${reqId}] error:`, err.stack || err.message);
    if (err instanceof HandleHeldByAnother) {
      endText(res, 409, "The Bluesky handle that belongs to your username is held by another account. Ask an administrator to release it.");
      return;
    }
    if (pdsMessageIncludes(err, "Email already taken")) {
      endText(res, 409, "Another Bluesky account on this server already uses your e-mail address, most likely a legacy kc- account. Ask an administrator to delete it.");
      return;
    }
    endText(res, 500, `Broker error: ${escapeHtml(err.message)}`);
  }
});

server.listen(CONFIG.listenPort, () => {
  console.log(`[broker] listening on ${CONFIG.listenPort}, social-app=${CONFIG.socialAppUrl}, pds=${CONFIG.pdsUrl}, pds-internal=${CONFIG.pdsInternalUrl}`);
});
