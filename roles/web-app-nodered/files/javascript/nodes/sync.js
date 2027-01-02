"use strict";

const { join } = require("node:path");

const { load } = require("../engine/loader");
const { describe } = require("../engine/engine");
const { PublicError } = require("../engine/http");
const { failedItems } = require("../engine/mail");

const PAGE = join(__dirname, "..", "page");
const PAGE_FILES = { "/": "index.html", "/runs.js": "runs.js", "/page.css": "page.css" };

module.exports = function register(RED) {
  const { engine, store, syncs, mail, editor, held } = RED.settings.infinito;
  const leaving = new Set();
  const mark = (sync, { key, revision }) => JSON.stringify([sync, key, revision]);

  function SyncRun(options) {
    RED.nodes.createNode(this, options);
    const id = options.sync;
    let rules;
    try {
      rules = load(syncs, id);
      engine.activate(id, rules, JSON.parse(this.credentials?.config ?? "{}"));
      this.status({ fill: "green", shape: "dot", text: "active" });
    } catch (error) {
      this.status({ fill: "red", shape: "ring", text: describe(error) });
      this.error(`${id}: ${describe(error)}`);
      return;
    }

    this.on("input", (msg, send, done) => {
      engine.run(id, String(msg.cause || "interval")).then(
        (entry) => {
          if (entry) {
            this.status({ fill: entry.errors ? "yellow" : "green", shape: "dot", text: entry.finishedAt.toISOString() });
            const { unmailed, recipients, ...payload } = entry;
            const items = mail ? unmailed.filter((item) => !leaving.has(mark(id, item))) : [];
            items.forEach((item) => leaving.add(mark(id, item)));
            send([{ ...msg, payload }, items.length ? failedItems(id, items, mail, recipients) : null]);
          }
          done();
        },
        (error) => {
          this.status({ fill: "red", shape: "ring", text: describe(error) });
          done(`${id}: ${describe(error)}`);
        },
      );
    });
    this.on("close", () => engine.deactivate(id, rules));
  }

  function SyncNotice(options) {
    RED.nodes.createNode(this, options);
    const id = options.sync;
    const warn = (error) => this.warn(`${id}: ${describe(error)}`);
    this.on("input", (msg, send, done) => {
      const notice = { headers: msg.req.headers, body: msg.payload };
      const reply = (statusCode, payload = "", cause = null) => {
        send([{ ...msg, statusCode, payload }, cause]);
        done();
      };
      let accepted = false;
      try {
        accepted = engine.accepts(id, notice);
      } catch (error) {
        warn(error);
      }
      if (!accepted) {
        reply(403);
      } else if (engine.answers(id)) {
        engine.answer(id, notice).then(
          (payload) => reply(200, payload),
          (error) => {
            warn(error);
            reply(503);
          },
        );
      } else {
        reply(202, "", { cause: "notice" });
      }
    });
  }

  function SyncMailed(options) {
    RED.nodes.createNode(this, options);
    this.on("input", (msg, send, done) => {
      const { sync, items } = msg.infinito;
      const outcome = msg.error ? Promise.reject(new PublicError(`the mail did not leave: ${msg.error.message}`)) : store.markMailed(sync, items);
      outcome
        .finally(() => items.forEach((item) => leaving.delete(mark(sync, item))))
        .then(
          () => done(),
          (error) => done(`${sync}: ${describe(error)}`),
        );
    });
    this.on("close", () => leaving.clear());
  }

  RED.nodes.registerType("sync run", SyncRun, { credentials: { config: { type: "password" } } });
  RED.nodes.registerType("sync notice", SyncNotice);
  RED.nodes.registerType("sync mailed", SyncMailed);

  for (const [path, file] of Object.entries(PAGE_FILES)) {
    RED.httpNode.get(path, (request, response) => response.sendFile(join(PAGE, file)));
  }

  RED.httpNode.get("/runs.json", (request, response) => {
    engine.overview().then(
      (overview) => response.json({ editor, held: held && !overview.length, person: request.person.username, syncs: overview }),
      () => response.status(503).json({}),
    );
  });

  RED.httpNode.get("/health", (request, response) => {
    engine.stale().then(
      (late) => response.status(late.length ? 503 : 200).json({ late }),
      () => response.status(503).json({ late: engine.active }),
    );
  });
};
