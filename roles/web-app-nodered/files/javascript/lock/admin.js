"use strict";

const { deployHeader } = require("../identity");

const API = { "Node-RED-API-Version": "v2" };

class Admin {
  /**
   * @param {object} options
   * @param {string} options.url of the admin API
   * @param {string} options.secret of the platform proxy
   * @param {typeof import("../engine/http").request} options.request
   */
  constructor({ url, secret, request }) {
    this.url = `${url}/flows`;
    this.headers = { ...API, ...deployHeader(secret) };
    this.request = request;
  }

  /** @returns {Promise<{flows: object[], rev: string}>} */
  async read() {
    return (await this.request(this.url, { headers: this.headers })).json;
  }

  /**
   * @param {object[]} flows
   * @param {string} rev the revision they were built on; another one in between refuses the call
   */
  write(flows, rev) {
    return this.request(this.url, {
      method: "POST",
      headers: { ...this.headers, "Node-RED-Deployment-Type": "full" },
      json: { flows, rev },
    });
  }
}

module.exports = { Admin };
