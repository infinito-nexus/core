/**
 * Environment:
 *   UPTIME_KUMA_GATED: "true" when the proxy signs people in, else "false".
 *   UPTIME_KUMA_GATE_HEADER: the header the proxy sets on its gated locations.
 *   UPTIME_KUMA_GATE_SECRET: the value of that header; the deploy sends it too.
 *   UPTIME_KUMA_PUBLIC_PAGE: slug of the public status page, empty for none.
 */

const { createHash, timingSafeEqual } = require("node:crypto");
const client = require("/app/server/client");
const { Settings } = require("/app/server/settings");
const { UptimeKumaServer } = require("/app/server/uptime-kuma-server");
const StatusPage = require("/app/server/model/status_page");

const CONNECTION_MS = 5 * 60 * 1000;
const VISITOR_EVENTS = ["login", "loginByToken", "needSetup"];

const {
  UPTIME_KUMA_GATED: gate,
  UPTIME_KUMA_GATE_HEADER: header,
  UPTIME_KUMA_GATE_SECRET: secret,
  UPTIME_KUMA_PUBLIC_PAGE: publicPage,
} = process.env;
if (!["true", "false"].includes(gate) || !header || !secret || publicPage === undefined) {
  throw new Error("The environment of the preload is not complete");
}

const gated = gate === "true";
const digest = (value) => createHash("sha256").update(String(value)).digest();
const isTrusted = ({ headers }) => timingSafeEqual(digest(headers[header.toLowerCase()]), digest(secret));
const refuseUnless = (isOpen) => (request, response, next) => (isOpen(request) ? next() : response.sendStatus(403));

const storedSetting = Settings.get;
Settings.get = async (key) => (key === "disableAuth" ? gated : storedSetting(key));

const { app, io } = UptimeKumaServer.getInstance();

if (gated) {
  io.engine.use((request, response, next) => next(isTrusted(request) ? undefined : new Error("Sign in at the proxy first")));
  io.engine.on("connection", (connection) => {
    const limit = setTimeout(() => connection.close(), CONNECTION_MS);
    connection.once("close", () => clearTimeout(limit));
  });
  const { sendInfo } = client;
  client.sendInfo = (socket) => sendInfo(socket);
  app.use("/metrics", refuseUnless(isTrusted));
}
io.use((socket, next) => {
  const trusted = isTrusted(socket.handshake);
  socket.use(([event], proceed) => {
    const isKnown = trusted || socket.userID || VISITOR_EVENTS.includes(event);
    proceed(isKnown && !String(event).startsWith("cloudflared_") ? undefined : new Error("Not allowed here"));
  });
  next();
});

if (publicPage) {
  app.use(
    [`/status/${publicPage}`, `/api/status-page/${publicPage}`, `/api/status-page/heartbeat/${publicPage}`],
    (request, response, next) => {
      request.isPublicPage = true;
      next();
    },
  );
}
app.use(
  ["/status", "/status-page", "/api/status-page", "/api/badge"],
  refuseUnless((request) => request.isPublicPage || isTrusted(request)),
);
app.get(
  ["/", "/api/entry-page"],
  refuseUnless((request) => {
    const mappedPage = StatusPage.domainMappingList[request.hostname];
    return mappedPage === undefined || mappedPage === publicPage || isTrusted(request);
  }),
);
