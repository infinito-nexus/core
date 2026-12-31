"use strict";

const { NEW } = require("./match");
const { mail, phone, street, text, vat } = require("./values");

const CUSTOMER = ["name", "customer_name", "customer_type", "tax_id", "disabled", "customer_primary_address", "espocrm_number", "modified"];
const ADDRESS = ["name", "address_line1", "address_line2", "city", "state", "pincode", "country", "phone", "email_id", "is_primary_address", "modified"];
const CONTACT = ["name", "first_name", "last_name", "phone", "mobile_no", "email_id", "espocrm_number", "modified"];
const COMPANIES = ["Company", "Partnership"];
const DOCTYPES = { company: "Customer", contact: "Contact" };
const ADDRESS_FIELDS = { town: "city", state: "state", postcode: "pincode", country: "country", phone: "phone", mail: "email_id" };
const NEEDED = ["street", "town", "country"];

const numberOf = (value) => (text(value).toLowerCase() === NEW ? NEW : text(value));

/**
 * @param {string} local a time as ERPNext writes it, in the time zone of its site
 * @param {string} zone
 * @returns {number} milliseconds since 1970
 */
function instant(local, zone) {
  const wall = Date.parse(`${local.replace(" ", "T").slice(0, 23)}Z`);
  const format = new Intl.DateTimeFormat("sv-SE", { timeZone: zone, dateStyle: "short", timeStyle: "medium" });
  const ahead = (time) => Date.parse(`${format.format(time).replace(" ", "T")}Z`) - Math.floor(time / 1000) * 1000;
  return wall - ahead(wall - ahead(wall));
}

/** @returns {object[]} the rows of a contact with another main entry; its other entries stay */
function withMain(rows, column, flags, value) {
  const main = flags.map((flag) => rows.find((row) => row[flag])).find(Boolean);
  if (!value) {
    return rows.filter((row) => row !== main);
  }
  return main ? rows.map((row) => (row === main ? { ...row, [column]: value } : row)) : [...rows, { [column]: value, [flags[0]]: 1 }];
}

/** @returns {{first_name: string, last_name: string}} ERPNext asks for a first name, so a single name goes there */
const personName = ({ firstName, lastName }) => ({ first_name: firstName || lastName, last_name: firstName ? lastName : "" });

/**
 * @param {string} kind
 * @param {{address?: string, values: Record<string, string>}} entry
 * @param {Record<string, string>} writes
 * @param {Set<string>} countries the names ERPNext knows
 * @returns {Record<string, string>} why a value cannot be stored, by field
 */
function refuses(kind, { address, values }, writes, countries) {
  const names = Object.keys(writes).filter((name) => name !== "name");
  if (kind !== "company" || names.length === 0) {
    return {};
  }
  const whole = { ...values, ...writes };
  const missing = NEEDED.filter((name) => !whole[name]);
  const reasons = [
    ...missing.map((name) => [name, `an address in ERPNext needs a ${name}`]),
    ...(whole.country && !countries.has(whole.country) ? [["country", "ERPNext does not know the country"]] : []),
  ];
  if (address) {
    return Object.fromEntries(reasons.filter(([name]) => name in writes));
  }
  return reasons.length > 0 ? Object.fromEntries(names.map((name) => [name, reasons[0][1]])) : {};
}

/**
 * The part of ERPNext this sync uses. No address of a request holds the id of a contact, because that id is a name of
 * a person and the address of a failed request is shown to everybody who may read the runs.
 *
 * @param {{PublicError: typeof Error, request: Function}} helpers
 * @param {{url: string, token: string}} settings token: API key and API secret, one after the other in equal halves
 */
function erpnext({ PublicError, request }, { url, token }) {
  const half = token.length / 2;
  const headers = { Authorization: `token ${token.slice(0, half)}:${token.slice(half)}` };
  const ask = async (path, options = {}) => (await request(`${url}/api/${path}`, { headers, ...options })).json;
  const send = async (method, json) => (await ask(`method/frappe.client.${method}`, { method: "POST", json })).message;
  const change = (doctype, name, fieldname) => send("set_value", { doctype, name, fieldname });
  const insert = (doc) => send("insert", { doc });

  async function list(doctype, fields, filters) {
    const query = new URLSearchParams({
      fields: JSON.stringify(fields),
      filters: JSON.stringify(filters),
      order_by: `\`tab${doctype}\`.\`creation\` asc`,
      limit_page_length: "0",
    });
    return (await ask(`resource/${doctype}?${query}`)).data;
  }

  const linked = (doctype, fields, filters, customer) =>
    list(
      doctype,
      [...fields, "links.link_name as customer"],
      [...filters, ["Dynamic Link", "link_doctype", "=", "Customer"], ...(customer ? [["Dynamic Link", "link_name", "=", customer]] : [])],
    );

  async function clock() {
    const zone = (await ask("method/frappe.client.get_time_zone")).message.time_zone;
    if (!zone) {
      throw new PublicError("ERPNext has no time zone in its system settings");
    }
    return (local) => instant(local, zone);
  }

  async function companies(only) {
    const [time, customers, addresses] = await Promise.all([
      clock(),
      list("Customer", CUSTOMER, only ? [["name", "=", only]] : []),
      linked("Address", ADDRESS, [["disabled", "=", 0]], only),
    ]);
    const byCustomer = Map.groupBy(addresses, ({ customer }) => customer);
    return customers.map((row) => {
      const own = byCustomer.get(row.name) ?? [];
      const address =
        own.find(({ name }) => name === row.customer_primary_address) ?? own.find((entry) => entry.is_primary_address) ?? own[0] ?? {};
      const values = {
        name: text(row.customer_name),
        street: street(address.address_line1, address.address_line2),
        town: text(address.city),
        state: text(address.state),
        postcode: text(address.pincode),
        country: text(address.country),
        phone: phone(address.phone),
        mail: mail(address.email_id),
      };
      return {
        id: row.name,
        number: numberOf(row.espocrm_number),
        proof: vat(row.tax_id),
        person: !COMPANIES.includes(row.customer_type),
        fresh: COMPANIES.includes(row.customer_type) && !row.disabled,
        address: address.name,
        values,
        changed: address.modified ? time(address.modified) : 0,
        times: { name: time(row.modified) },
      };
    });
  }

  async function contacts(only) {
    const [time, rows] = await Promise.all([clock(), linked("Contact", CONTACT, only ? [["name", "=", only]] : [])]);
    return [...Map.groupBy(rows, ({ name }) => name).values()].map((same) => {
      const [row] = same;
      const [first, last] = [text(row.first_name), text(row.last_name)];
      const values = { firstName: last && first, lastName: last || first, phone: phone(row.phone || row.mobile_no), mail: mail(row.email_id) };
      return {
        id: row.name,
        number: numberOf(row.espocrm_number),
        proof: "",
        fresh: values.lastName !== "",
        companies: same.map(({ customer }) => customer),
        values,
        changed: time(row.modified),
      };
    });
  }

  const readers = { company: companies, contact: contacts };

  /** @returns {Promise<string|undefined>} the id of the entry a run that broke off created for another one */
  const numbered = async (kind, number) => (await list(DOCTYPES[kind], ["name"], [["espocrm_number", "=", number]]))[0]?.name;

  async function create(kind, { number, values, company }) {
    const doc =
      kind === "company"
        ? { doctype: "Customer", customer_name: values.name, customer_type: "Company" }
        : { doctype: "Contact", ...personName(values), links: [{ link_doctype: "Customer", link_name: company }] };
    return (await insert({ ...doc, espocrm_number: number })).name;
  }

  async function writeCompany({ id, address, values }, writes, number) {
    const { name, street: lines, ...rest } = writes;
    const own = { ...(name === undefined ? {} : { customer_name: name }), ...number };
    if (Object.keys(own).length > 0) {
      await change("Customer", id, own);
    }
    const [first, second = ""] = (lines ?? "").split("\n");
    const place = {
      ...(lines === undefined ? {} : { address_line1: first, address_line2: second }),
      ...Object.fromEntries(Object.entries(rest).map(([field, value]) => [ADDRESS_FIELDS[field], value])),
    };
    if (Object.keys(place).length === 0) {
      return;
    }
    if (address) {
      await change("Address", address, place);
      return;
    }
    const links = [{ link_doctype: "Customer", link_name: id }];
    await insert({ doctype: "Address", address_title: name ?? values.name, address_type: "Billing", is_primary_address: 1, links, ...place });
  }

  async function writeContact({ id, values }, writes, number) {
    const renamed = "firstName" in writes || "lastName" in writes ? personName({ ...values, ...writes }) : {};
    const doc = { ...renamed, ...number };
    if ("phone" in writes || "mail" in writes) {
      const query = new URLSearchParams({ doctype: "Contact", name: id });
      const { phone_nos: phones, email_ids: mails } = (await ask(`method/frappe.client.get?${query}`)).message;
      Object.assign(
        doc,
        "phone" in writes ? { phone_nos: withMain(phones, "phone", ["is_primary_phone", "is_primary_mobile_no"], writes.phone) } : {},
        "mail" in writes ? { email_ids: withMain(mails, "email_id", ["is_primary"], writes.mail) } : {},
      );
    }
    if (Object.keys(doc).length > 0) {
      await change("Contact", id, doc);
    }
  }

  const writers = { company: writeCompany, contact: writeContact };

  return {
    all: (kind) => readers[kind](),
    countries: () => list("Country", ["name", "code"], []),
    create,
    numbered,
    one: async (kind, id) => (await readers[kind](id))[0],
    write: (kind, entry, writes, number) => writers[kind](entry, writes, number === undefined ? {} : { espocrm_number: number }),
  };
}

module.exports = { erpnext, instant, refuses, withMain };
