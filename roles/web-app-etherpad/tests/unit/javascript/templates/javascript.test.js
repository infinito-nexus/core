// covers: roles/sys-front-inj-javascript/templates/profile_lock.js.j2 roles/web-app-etherpad/meta/forms.yml
// covers: roles/web-app-etherpad/files/javascript/ep_infinito_sso/index.js

const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../..");
const ROLE = path.join(PROJECT_ROOT, "roles/web-app-etherpad");
const plugin = require(path.join(ROLE, "files/javascript/ep_infinito_sso/index.js"));

const read = (file) => fs.readFileSync(file, "utf8");
const SELECTOR = read(path.join(ROLE, "meta/forms.yml")).match(/selector: "(.+)"/)[1];
const WARNING = "Managed by your central account.";

function render(locks) {
  const values = {
    "lookup('field_locks', application_id).locks | to_inline_js": locks,
    "lookup('template', 'roles/sys-front-inj-javascript/templates/profile_lock_catalogue.json.j2')": {
      en: { locked: WARNING },
    },
  };
  return read(path.join(ROLE, "templates/javascript.js.j2"))
    .replace(/{% include '([^']+)' %}/g, (statement, file) => read(path.join(PROJECT_ROOT, file)))
    .replace(/{{ (.+?) }}/g, (statement, expression) => JSON.stringify(values[expression]));
}

function nameField(origin) {
  const args = {
    content: '<input type="text" id="myusernameedit">',
    renderContext: { req: { session: { user: { username: "biber", is_admin: false, origin } } } },
  };
  plugin.eejsBlock_userlist("eejsBlock_userlist", args);
  const [, id, attribute] = SELECTOR.match(/^#([\w-]+)\[([\w-]+)\]$/);
  return {
    field: { tagName: "INPUT", type: "text", readOnly: false, title: "", style: {}, setAttribute() {} },
    matches: args.content.includes(`id="${id}"`) && args.content.includes(` ${attribute}`),
  };
}

function open({ pathname, origin }) {
  const { field, matches } = nameField(origin);
  const document = {
    readyState: "complete",
    documentElement: { lang: "en" },
    getElementById: () => null,
    querySelectorAll: (selector) => (selector === SELECTOR && matches ? [field] : []),
  };
  vm.runInNewContext(render([{ page: "/p/", selector: SELECTOR, label: null, path: null, secret: false }]), {
    document,
    location: { pathname, search: "", hash: "" },
    navigator: { language: "en" },
    window: { addEventListener() {} },
    MutationObserver: class {
      observe() {}
    },
  });
  return { readOnly: field.readOnly, title: field.title };
}

test("the name of a person from the gate is locked in a pad and says why", () => {
  assert.deepEqual(open({ pathname: "/p/pad", origin: "gate" }), { readOnly: true, title: WARNING });
});

test("a guest keeps the name field, and the start page locks nothing", () => {
  assert.deepEqual(open({ pathname: "/p/pad", origin: "guest" }), { readOnly: false, title: "" });
  assert.deepEqual(open({ pathname: "/", origin: "gate" }), { readOnly: false, title: "" });
});
