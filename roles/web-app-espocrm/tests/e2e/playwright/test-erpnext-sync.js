const { test, expect, request } = require("@playwright/test");

const { assertUnauthenticatedLanding, decodeDotenvQuotedValue, gotoOnion, inAppLogout, requireDotenvValue } = require("./personas");
const { skipUnlessServiceEnabled } = require("./service-gating");
const { appBaseUrl, signInThroughForm } = require("./_form");
const { espoApi } = require("./_shared");
const { resolveTimeout } = require("./timeouts");

test.use({ ignoreHTTPSErrors: true });

const SYNC_WAIT = 180_000;
const NUMBER = "espocrm_number";

/**
 * Args:
 *   address: the base URL of ERPNext.
 *   key: an API key and its secret, as ERPNext reads them.
 * Returns:
 *   a function that sends one request below `/api/` and returns the JSON of its answer, and one that ends the session.
 */
async function openErpnext(address, key) {
  const context = await request.newContext({ ignoreHTTPSErrors: true, extraHTTPHeaders: { Authorization: `token ${key}` } });
  const send = async (method, path, data) => {
    const answer = await context.fetch(`${address}/api/${path}`, { method, data, timeout: resolveTimeout(60_000) });
    expect(answer.ok(), `${method} ${path}: HTTP ${answer.status()}`).toBe(true);
    return answer.json();
  };
  return { send, close: () => context.dispose() };
}

/**
 * Args:
 *   work: gets an account of the sales team, because the API bot manages the system and reaches no customer.
 */
async function withSales(work) {
  const address = requireDotenvValue(process.env.ERPNEXT_BASE_URL, "ERPNEXT_BASE_URL").replace(/\/$/, "");
  const both = decodeDotenvQuotedValue(process.env.ERPNEXT_API_KEY_SECRET);
  const bot = await openErpnext(address, `${both.slice(0, both.length / 2)}:${both.slice(both.length / 2)}`);
  const user = `sales-${Date.now()}@example.org`;
  const roles = ["Sales Master Manager", "Sales User"].map((role) => ({ role }));
  await bot.send("POST", "resource/User", { email: user, first_name: "Sales", send_welcome_email: 0, roles });
  const { message } = await bot.send("POST", "method/frappe.core.doctype.user.user.generate_keys", { user });
  const { send, close } = await openErpnext(address, `${message.api_key}:${message.api_secret}`);
  const list = async (doctype, fields, filters) => {
    const query = new URLSearchParams({ fields: JSON.stringify(fields), filters: JSON.stringify(filters) });
    return (await send("GET", `resource/${doctype}?${query}`)).data;
  };
  const customers = (name) => list("Customer", ["name", "customer_name", NUMBER], [["customer_name", "=", name]]);
  const linked = (doctype, fields, customer) =>
    list(doctype, ["name", ...fields], [["Dynamic Link", "link_doctype", "=", "Customer"], ["Dynamic Link", "link_name", "=", customer]]);
  const add = async (doctype, values) => (await send("POST", `resource/${doctype}`, values)).data;
  const change = (doctype, name, values) => send("PUT", `resource/${doctype}/${encodeURIComponent(name)}`, values);
  try {
    await work({ add, change, customers, linked });
  } finally {
    await close();
    await bot.send("DELETE", `resource/User/${encodeURIComponent(user)}`);
    await bot.close();
  }
}

/**
 * Args:
 *   page: a page that holds the EspoCRM session of an administrator.
 * Returns:
 *   what the test does in EspoCRM, every refused request failing the test.
 */
function espocrm(page) {
  const send = async (method, path, data) => {
    const answer = await espoApi(page, method, path, data);
    expect(answer.error, `${method} ${path}: HTTP ${answer.status}`).toBe("");
    return answer.json;
  };
  const find = async (entity, field, value) => {
    const query = new URLSearchParams({ "where[0][type]": "equals", "where[0][attribute]": field, "where[0][value]": value });
    return (await send("GET", `${entity}?${query}`)).list;
  };
  return {
    companies: (name) => find("Account", "name", name),
    contacts: (company) => find("Contact", "accountId", company),
    company: (id) => send("GET", `Account/${id}`),
    add: (entity, values) => send("POST", entity, values),
    change: (entity, id, values) => send("PUT", `${entity}/${id}`, values),
  };
}

/**
 * Args:
 *   list: asks an application for its entries, again and again because the sync runs beside the test.
 *   wanted: whether an entry is the one waited for.
 *   message: shown when it never comes.
 */
async function arrives(list, wanted, message) {
  let found;
  await expect
    .poll(
      async () => {
        found = (await list()).find(wanted);
        return Boolean(found);
      },
      { timeout: resolveTimeout(SYNC_WAIT), intervals: [resolveTimeout(5_000)], message },
    )
    .toBe(true);
  return found;
}

test("erpnext sync: a company and its contact are one customer in both applications, and an equal name alone joins nothing", async ({ page }) => {
  skipUnlessServiceEnabled("nodered");
  skipUnlessServiceEnabled("erpnext");
  test.skip(process.env.ERPNEXT_SYNC_ENABLED !== "true", "ERPNEXT_SYNC_ENABLED is not true");
  test.setTimeout(resolveTimeout(7 * SYNC_WAIT));
  const key = Date.now();
  const names = { left: `Garden ${key}`, right: `Forest ${key}`, both: `Meadow ${key}` };
  const contact = { first_name: "Dora", last_name: `Doe ${key}` };

  await signInThroughForm(
    page,
    requireDotenvValue(process.env.ADMIN_USERNAME, "ADMIN_USERNAME"),
    requireDotenvValue(process.env.ADMIN_PASSWORD, "ADMIN_PASSWORD"),
    "the platform administrator signs in to EspoCRM through the directory",
  );
  const crm = espocrm(page);

  await withSales(async (erp) => {
    const twin = await erp.add("Customer", { customer_name: names.both, customer_type: "Company", disabled: 1 });
    await crm.add("Account", { name: names.both });
    await erp.change("Customer", twin.name, { disabled: 0 });

    const customer = await erp.add("Customer", { customer_name: names.left, customer_type: "Company" });
    await erp.add("Contact", { ...contact, links: [{ link_doctype: "Customer", link_name: customer.name }] });
    let company;

    await test.step("a customer of ERPNext and its contact stand in EspoCRM once, each with the number of the other", async () => {
      company = await arrives(() => crm.companies(names.left), ({ erpnextNumber }) => erpnextNumber === customer.name, "EspoCRM shows the customer");
      await arrives(() => crm.contacts(company.id), ({ lastName }) => lastName === contact.last_name, "EspoCRM shows the contact");
      await arrives(() => erp.customers(names.left), (entry) => entry[NUMBER] === company.id, "ERPNext knows the number of the company");
      await gotoOnion(page, `${appBaseUrl}/#Account/view/${company.id}`);
      await expect(page.locator("#main")).toContainText(names.left, { timeout: resolveTimeout(60_000) });
      await expect(page.locator("#main")).toContainText("Number in ERPNext");
    });

    await test.step("a company of EspoCRM stands in ERPNext with its address", async () => {
      const place = { billingAddressStreet: "Way 1", billingAddressCity: "Berlin", billingAddressCountry: "Germany" };
      const made = await crm.add("Account", { name: names.right, phoneNumber: "+4930123456", ...place });
      const found = await arrives(() => erp.customers(names.right), (entry) => entry[NUMBER] === made.id, "ERPNext shows the company");
      const address = await arrives(() => erp.linked("Address", ["city", "phone"], found.name), ({ city }) => city === "Berlin", "ERPNext shows the address");
      expect(address.phone).toBe("+4930123456");

      await erp.change("Address", address.name, { city: "Hamburg" });
      await crm.change("Account", made.id, { phoneNumber: "+4930654321" });
      await arrives(async () => [await crm.company(made.id)], (entry) => entry.billingAddressCity === "Hamburg", "the new town reaches EspoCRM");
      await arrives(() => erp.linked("Address", ["city", "phone"], found.name), ({ phone }) => phone === "+4930654321", "the new phone number reaches ERPNext");
      expect((await crm.company(made.id)).phoneNumber).toBe("+4930654321");
    });

    await test.step("two entries that share only their name stay apart, and none is made again", async () => {
      const lefts = await erp.customers(names.both);
      const rights = await crm.companies(names.both);
      expect(lefts.map((entry) => entry[NUMBER] || "")).toEqual([""]);
      expect(rights.map(({ erpnextNumber }) => erpnextNumber || "")).toEqual([""]);
      expect(await crm.companies(names.left)).toHaveLength(1);
      expect(await erp.customers(names.right)).toHaveLength(1);
    });
  });

  await inAppLogout(page);
  await assertUnauthenticatedLanding(page, appBaseUrl);
});
