"use strict";

const assert = require("node:assert/strict");
const { EventEmitter } = require("node:events");
const test = require("node:test");

const { connect } = require("../../../../../files/javascript/engine/database");

const access = { host: "db.example", port: 5432, database: "left", user: "sync", password: "hidden" };

function clientOf(login) {
  return class extends EventEmitter {
    constructor(options) {
      super();
      this.options = options;
    }

    connect() {
      return login();
    }
  };
}

test("a rule gets a connection that outlives the loss of its server", async () => {
  const client = await connect(access, clientOf(async () => {}));
  assert.deepEqual({ ...client.options, connectionTimeoutMillis: null }, { ...access, connectionTimeoutMillis: null });
  assert.equal(client.emit("error", new Error("terminating connection")), true);
});

test("a database that cannot be used is named without the credentials, and may be back later", async () => {
  const refused = clientOf(() => Promise.reject(Object.assign(new Error('password "hidden" is wrong'), { code: "28P01" })));
  await assert.rejects(connect(access, refused), { message: "The database left on db.example cannot be used (28P01)", transient: true });
});
