const https = require("node:https");
const net = require("node:net");
const { loadInternals } = require(process.env.INTERNALS);

/**
 * Args:
 *   hello: the first bytes a TLS client sent, a ClientHello record.
 *
 * Returns:
 *   The host name of its SNI extension, "" when it carries none.
 */
function serverName(hello) {
  let at = 5 + 4 + 2 + 32;
  at += 1 + hello[at];
  at += 2 + hello.readUInt16BE(at);
  at += 1 + hello[at];
  const end = at + 2 + hello.readUInt16BE(at);
  at += 2;
  while (at < end) {
    const type = hello.readUInt16BE(at);
    const length = hello.readUInt16BE(at + 2);
    if (type === 0) {
      return hello.toString("latin1", at + 9, at + 9 + hello.readUInt16BE(at + 7));
    }
    at += 4 + length;
  }
  return "";
}

/**
 * Args:
 *   url: the URL to post to.
 *
 * Returns:
 *   A promise that settles with the answer of a plain Node request, which resolves the host by name.
 */
function postByName(url) {
  return new Promise((resolve, reject) => {
    https.request(url, { method: "POST", rejectUnauthorized: false }).on("response", resolve).on("error", reject).end();
  });
}

const seen = [];
const server = net.createServer((socket) => {
  socket.once("data", (hello) => {
    seen.push(serverName(hello));
    socket.destroy();
  });
});

server.listen(0, "127.0.0.1", async () => {
  const { port } = server.address();
  const origin = `https://${process.env.NAME}:${port}`;
  const url = process.env.SCENARIO === "outside" ? `https://other.${process.env.NAME}:${port}/token` : `${origin}/token`;
  let outcome = "answered";
  try {
    if (process.env.SCENARIO === "by-name") {
      await postByName(url);
    } else {
      const { sharedTargetRequest } = loadInternals(
        process.env.FIXTURE,
        ["sharedTargetRequest"],
        { "node:https": https, "./timeouts": { resolveTimeout: (ms) => ms } },
        { Buffer, URL, URLSearchParams },
      );
      await sharedTargetRequest(origin, "127.0.0.1").post(url, { form: { grant_type: "password" } });
    }
  } catch (error) {
    outcome = error.message;
  }
  server.close();
  process.stdout.write(`${JSON.stringify({ seen, outcome })}\n`);
});
