"use strict";

/**
 * @param {Record<string, string|undefined>} variables
 */
function reader(variables) {
  function text(name) {
    const value = variables[name];
    if (value === undefined || value === "") {
      throw new Error(`${name} is not set`);
    }
    return value;
  }

  function number(name) {
    const value = Number(text(name));
    if (!Number.isFinite(value)) {
      throw new Error(`${name} is no number`);
    }
    return value;
  }

  function flag(name) {
    const value = text(name);
    if (value !== "true" && value !== "false") {
      throw new Error(`${name} is neither true nor false`);
    }
    return value === "true";
  }

  return { text, number, flag };
}

/**
 * @param {Record<string, string|undefined>} variables
 * @returns {object} what the settings file, the engine and the deploy need to know
 */
function configuration(variables) {
  const { text, number, flag } = reader(variables);
  return {
    port: number("NODERED_PORT"),
    open: flag("NODERED_LOCK_OPEN"),
    secret: text("NODERED_PROXY_SECRET"),
    credentialSecret: text("NODERED_CREDENTIAL_SECRET"),
    groups: {
      administrator: text("NODERED_GROUP_ADMINISTRATOR"),
      editor: text("NODERED_GROUP_EDITOR"),
      viewer: text("NODERED_GROUP_VIEWER"),
    },
    local: flag("NODERED_SSO_ENABLED")
      ? null
      : { username: text("NODERED_LOCAL_USERNAME"), password: text("NODERED_LOCAL_PASSWORD") },
    database: {
      host: text("NODERED_DATABASE_HOST"),
      port: number("NODERED_DATABASE_PORT"),
      database: text("NODERED_DATABASE_NAME"),
      user: text("NODERED_DATABASE_USER"),
      password: text("NODERED_DATABASE_PASSWORD"),
    },
    retry: {
      maxTries: number("NODERED_RETRY_MAX_TRIES"),
      baseSeconds: number("NODERED_RETRY_BASE_SECONDS"),
      capSeconds: number("NODERED_RETRY_CAP_SECONDS"),
    },
    retentionDays: number("NODERED_RUN_RETENTION_DAYS"),
    mail: flag("NODERED_MAIL_ENABLED")
      ? {
          host: text("NODERED_MAIL_HOST"),
          port: number("NODERED_MAIL_PORT"),
          secure: flag("NODERED_MAIL_SECURE"),
          authenticated: flag("NODERED_MAIL_AUTH"),
          username: variables.NODERED_MAIL_USERNAME ?? "",
          password: variables.NODERED_MAIL_PASSWORD ?? "",
          from: text("NODERED_MAIL_FROM"),
          to: text("NODERED_MAIL_TO"),
        }
      : null,
  };
}

/**
 * @param {Record<string, string|undefined>} variables loses every variable of this role, so that no flow can read one
 */
function forget(variables) {
  for (const name of Object.keys(variables)) {
    if (name.startsWith("NODERED_")) {
      delete variables[name];
    }
  }
}

module.exports = { configuration, forget };
