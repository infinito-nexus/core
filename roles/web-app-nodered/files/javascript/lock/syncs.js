"use strict";

const { existsSync, mkdirSync, readFileSync, readdirSync, renameSync, rmSync, writeFileSync } = require("node:fs");
const { dirname, join } = require("node:path");

const { NAME } = require("../engine/loader");

const FILE = /^[a-z0-9_-]+(\/[a-z0-9_-]+)*\.(js|json|sql)$/;
const ENTRY = "index.js";

const same = (path, content) => existsSync(path) && readFileSync(path, "utf8") === content;

/**
 * @param {string} directory holding one folder per sync
 */
function syncFiles(directory) {
  const folder = (id) => {
    if (!NAME.test(id)) {
      throw new Error(`${id} is no name of a sync`);
    }
    return join(directory, id);
  };

  function installed() {
    return existsSync(directory) ? readdirSync(directory).filter((id) => NAME.test(id)).sort() : [];
  }

  /**
   * @param {string} id
   * @param {Record<string, string>} files path to content, among them index.js
   */
  function install(id, files) {
    const wrong = Object.keys(files).find((path) => !FILE.test(path));
    if (wrong !== undefined || !Object.hasOwn(files, ENTRY)) {
      throw new Error(wrong === undefined ? `${id} brings no ${ENTRY}` : `${id} brings ${wrong}, which is no file of a sync`);
    }
    const target = folder(id);
    const next = `${target}.next`;
    rmSync(next, { recursive: true, force: true });
    for (const [path, content] of Object.entries(files)) {
      mkdirSync(dirname(join(next, path)), { recursive: true });
      writeFileSync(join(next, path), content);
    }
    rmSync(target, { recursive: true, force: true });
    renameSync(next, target);
  }

  /** @returns {boolean} whether the folder of the sync holds exactly these files */
  function holds(id, files) {
    const target = folder(id);
    if (!existsSync(target)) {
      return false;
    }
    const lying = readdirSync(target, { recursive: true, withFileTypes: true }).filter((entry) => !entry.isDirectory());
    const wanted = Object.entries(files);
    return lying.length === wanted.length && wanted.every(([path, content]) => same(join(target, path), content));
  }

  const remove = (id) => rmSync(folder(id), { recursive: true, force: true });

  return { holds, install, installed, remove };
}

module.exports = { syncFiles };
