// covers: roles/web-app-polis/files/patch/mail.patch roles/web-app-polis/tests/unit/javascript/files/patch/_patched.js
const test = require("node:test");
const assert = require("node:assert/strict");
const { patched, run } = require("./_patched");

const SERVER = {
  SMTP_HOST: "mail.example.com",
  SMTP_PORT: "465",
  SMTP_TLS: "true",
  SMTP_STARTTLS: "false",
};

/**
 * Args:
 *   settings: the environment of the server.
 *
 * Returns:
 *   The function that sends a mail, the options of each connection it opened
 *   and each mail it sent.
 */
function load(settings) {
  const connections = [];
  const mails = [];
  const [source] = patched("mail.patch", "server/src/email/senders.ts").split("async function sendMultipleTextEmails");
  const { sendTextEmail } = run(
    source,
    {
      process: { env: settings },
      logger: { info: () => {} },
      nodemailer: {
        createTransport: (options) => {
          connections.push(options);
          return { sendMail: async (mail) => mails.push(mail) };
        },
      },
    },
    ["sendTextEmail"],
  );
  return { sendTextEmail, connections, mails };
}

test("a display name cannot add a recipient", async () => {
  const { sendTextEmail, mails } = load(SERVER);
  for (const recipient of ["real@example.com", 'Eve <other@example.org>, "x" <real@example.com>']) {
    await sendTextEmail("polis@example.com", recipient, "subject", "text");
  }
  assert.deepEqual(
    mails.map((mail) => mail.to.address),
    ["real@example.com", "real@example.com"],
  );
});

test("without a mail server nothing is sent and nothing fails", async () => {
  const { sendTextEmail, connections, mails } = load({});
  await sendTextEmail("polis@example.com", "real@example.com", "subject", "text");
  assert.deepEqual([connections, mails], [[], []]);
});

test("the connection never falls back to a weaker one than the platform names", () => {
  const [tls] = load(SERVER).connections;
  assert.equal(tls.secure, true);
  const [startTls] = load({ ...SERVER, SMTP_TLS: "false", SMTP_STARTTLS: "true" }).connections;
  assert.equal(startTls.requireTLS, true);
  assert.equal(startTls.ignoreTLS, false);
});

test("the server signs in only when the platform names an account", () => {
  assert.equal(load(SERVER).connections[0].auth, undefined);
  const [{ auth }] = load({ ...SERVER, SMTP_USERNAME: "polis", SMTP_PASSWORD: "fixture" }).connections;
  assert.equal(auth.user, "polis");
  assert.equal(auth.pass, "fixture");
});
