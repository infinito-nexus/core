const test = require("node:test");
const assert = require("node:assert/strict");
const crypto = require("node:crypto");
const path = require("node:path");

const PROJECT_ROOT = path.resolve(__dirname, "../../../../../../..");
const { loadInternals } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/internals.js"));
const { requireDotenvValue } = require(path.join(PROJECT_ROOT, "roles/test-e2e-playwright/files/personas/utils/dotenv.js"));
const { DOMAIN: PRIMARY_DOMAIN } = require(path.join(PROJECT_ROOT, "tests/unit/javascript/utils/domain.js"));

const SPEC = path.join(PROJECT_ROOT, "roles/web-app-moodle/tests/e2e/playwright/test-2fa-enrollment.js");
const EMAIL = "#id_email";
const MOODLE_FIELD_MAXLENGTH = { [EMAIL]: 100 };
const ONION_DOMAIN = "academy.4gjse3pnau23a6n4mowi4cljpegakwbrylevgc2ymqqfx7hw3ymw2zad.onion";
const SUFFIX = "mwulxhct139577";
const ROLES = ["fresh", "existing", "administrator", "late"];

process.env.CANONICAL_DOMAIN = ONION_DOMAIN;

function expect(target, message) {
  return {
    toBeEditable: async () => undefined,
    toHaveValue: async (wanted) => assert.equal(target.value(), wanted, message),
    toHaveLength: (length) => assert.equal(target.length, length, message),
    toEqual: (wanted) => assert.deepEqual(target, wanted, message),
    toHaveCount: async (count) => assert.equal(target.count(), count, message),
    toBeAttached: async () => assert.ok(target.count() > 0, message),
  };
}

const { createAccount, addToCohort } = loadInternals(
  SPEC,
  ["createAccount", "addToCohort"],
  {
    crypto,
    "@playwright/test": { test: () => undefined, expect },
    "./timeouts": { resolveTimeout: (ms) => ms },
    "./personas": { gotoOnion: async () => undefined, recordVideoOptions: () => ({}), requireDotenvValue },
  },
  { URLSearchParams },
);

/**
 * Returns:
 *   The page double of Moodle's new user form, cutting a filled value at the field's maxlength as the browser does,
 *   and the list of email addresses its submit button sent.
 */
function newUserForm() {
  const values = new Map();
  const submitted = [];
  const page = {
    locator: (selector) => ({
      value: () => values.get(selector) ?? "",
      fill: async (value) => values.set(selector, value.slice(0, MOODLE_FIELD_MAXLENGTH[selector] ?? value.length)),
      isVisible: async () => false,
      click: async () => submitted.push(values.get(EMAIL)),
    }),
    waitForURL: async () => undefined,
    evaluate: async () => [{ id: 7 }],
  };
  return { page, submitted };
}

/**
 * Args:
 *   domain: the DOMAIN_PRIMARY the spec reads.
 *   username: login name of the probe account.
 *
 * Returns:
 *   The pending createAccount call and the email addresses the form submitted.
 */
function create(domain, username) {
  process.env.DOMAIN_PRIMARY = domain;
  const { page, submitted } = newUserForm();
  return { created: createAccount(page, "https://academy.example", username, `2FA probe ${SUFFIX}`), submitted };
}

/**
 * Args:
 *   lastname: last name of the probe account per role.
 *
 * Returns:
 *   The page double of Moodle's cohort assign form, whose user selector searches the full name, last name and email
 *   address from their start as Moodle's default search type does, and answers a key typed in two bursts with one
 *   search per burst; the probe accounts; and the ids its add button made members.
 */
function cohortForm(lastname) {
  const users = [
    { id: 2, firstname: "Admin", lastname: "User", email: `platformadmin@${PRIMARY_DOMAIN}` },
    { id: 21, firstname: "Infinito", lastname: `${SUFFIX.slice(0, 4)}0000 2FA late probe`, email: `infinito-2fa-late-${SUFFIX.slice(0, 4)}0000@${PRIMARY_DOMAIN}` },
    ...ROLES.map((role, index) => ({ id: 22 + index, firstname: "Infinito", lastname: lastname(role), email: `infinito-2fa-${role}-${SUFFIX}@${PRIMARY_DOMAIN}` })),
  ];
  const accounts = ROLES.map((role, index) => ({ id: 22 + index, username: `infinito-2fa-${role}-${SUFFIX}` }));
  const listeners = [];
  const members = [];
  let potential = users.map((user) => user.id);
  let selected = [];
  const search = (term) => {
    const found = users.filter((user) => [`${user.firstname} ${user.lastname}`, user.lastname, user.email].some((field) => field.toLowerCase().startsWith(term.toLowerCase())));
    potential = found.map((user) => user.id);
    const response = {
      url: () => "https://academy.example/user/selector/search.php",
      request: () => ({ postData: () => `selectorid=0&sesskey=0&search=${term}&userselector_searchtype=0` }),
      json: async () => ({ results: found.length ? [{ name: "Potential matching users", users: found.map((user) => ({ id: String(user.id), name: user.lastname })) }] : [] }),
    };
    listeners.forEach((listener) => listener(response));
  };
  const page = {
    waitForResponse: (predicate) => new Promise((resolve) => listeners.push((response) => predicate(response) && resolve(response))),
    locator: (selector) => ({
      pressSequentially: async (key) => {
        search(key.slice(0, 4));
        search(key);
      },
      count: () => {
        if (selector === "#addselect option") return potential.length;
        const member = selector.match(/^#removeselect option\[value='(\d+)'\]$/);
        return member && members.includes(Number(member[1])) ? 1 : 0;
      },
      selectOption: async (values) => {
        selected = values.map(Number).filter((id) => potential.includes(id));
        assert.equal(selected.length, values.length, "the select must offer every value");
      },
      click: async () => members.push(...selected),
    }),
  };
  return { page, accounts, members };
}

test("the cohort form adds exactly the probe accounts whose last names start with the search key", async () => {
  const { page, accounts, members } = cohortForm((role) => `${SUFFIX} 2FA ${role} probe`);

  await addToCohort(page, "https://academy.example", 3, SUFFIX, accounts);

  assert.deepEqual(members, accounts.map((account) => account.id));
});

test("negative control: a last name carrying the key after its first word is not found by Moodle's search, so the pass stops at the search before any add", async () => {
  const { page, accounts, members } = cohortForm((role) => `2FA ${role} probe ${SUFFIX}`);

  await assert.rejects(addToCohort(page, "https://academy.example", 3, SUFFIX, accounts), new RegExp(`the potential users matching ${SUFFIX} must be the probe accounts`));
  assert.deepEqual(members, []);
});

test("every probe account submits its whole address while the pass runs on the onion network", async () => {
  const usernames = ROLES.map((role) => `infinito-2fa-${role}-${SUFFIX}`);
  const submitted = [];
  for (const username of usernames) {
    const attempt = create(PRIMARY_DOMAIN, username);
    await attempt.created;
    submitted.push(...attempt.submitted);
  }

  assert.deepEqual(submitted, usernames.map((username) => `${username}@${PRIMARY_DOMAIN}`));
});

test("negative control: an address longer than Moodle's email field fails before the submit, naming the address", async () => {
  const attempt = create(ONION_DOMAIN, `infinito-2fa-existing-${SUFFIX}`);

  await assert.rejects(attempt.created, /the email field must hold all of infinito-2fa-existing-/);
  assert.deepEqual(attempt.submitted, []);
});
