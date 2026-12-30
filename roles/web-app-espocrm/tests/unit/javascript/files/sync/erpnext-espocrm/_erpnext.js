"use strict";

const ZONE = "Asia/Kolkata";
const AHEAD = 330 * 60_000;
const COUNTRIES = [
  { name: "Germany", code: "de" },
  { name: "France", code: "fr" },
];
const NEEDED = { Customer: ["customer_name", "customer_type"], Address: ["address_line1", "city", "country", "address_type"], Contact: ["first_name"] };

class ErpNext {
  /**
   * @param {() => Date} now
   * @param {{token: string}} account of the sync
   */
  constructor(now, account) {
    Object.assign(this, { now, account, zone: ZONE, tables: { Customer: [], Address: [], Contact: [], Country: COUNTRIES } });
  }

  #save(row, values) {
    const modified = new Date(this.now().getTime() + AHEAD).toISOString().replace("T", " ").replace("Z", "000");
    Object.assign(row, structuredClone(values), { modified });
    if (row.phone_nos) {
      const [mail] = row.email_ids;
      Object.assign(mail && row.email_ids.length === 1 ? mail : {}, { is_primary: 1 });
      row.phone = row.phone_nos.find((entry) => entry.is_primary_phone)?.phone ?? "";
      row.mobile_no = row.phone_nos.find((entry) => entry.is_primary_mobile_no)?.phone ?? "";
      row.email_id = row.email_ids.find((entry) => entry.is_primary)?.email_id ?? "";
    }
    return row;
  }

  /** @returns {object} the new record, named as ERPNext names it */
  add(doctype, values) {
    const wanted = {
      Customer: values.customer_name,
      Address: `${values.address_title}-${values.address_type}`,
      Contact: `${[values.first_name, values.last_name].filter(Boolean).join(" ")}-${values.links?.[0]?.link_name}`,
    }[doctype];
    const taken = this.tables[doctype].filter(({ name }) => name === wanted || name.startsWith(`${wanted} - `)).length;
    const lists = doctype === "Contact" ? { phone_nos: [], email_ids: [] } : {};
    const row = this.#save({ name: taken ? `${wanted} - ${taken}` : wanted, disabled: 0, ...lists }, values);
    this.tables[doctype].push(row);
    return row;
  }

  customer(name, values = {}) {
    return this.add("Customer", { customer_name: name, customer_type: "Company", ...values });
  }

  linked(doctype, customer, values) {
    return this.add(doctype, { ...values, links: [{ link_doctype: "Customer", link_name: customer.name }] });
  }

  address(customer, values = {}) {
    return this.linked("Address", customer, {
      address_title: customer.name,
      address_type: "Billing",
      address_line1: "Tree 2",
      city: "Bonn",
      country: "Germany",
      ...values,
    });
  }

  change(row, values) {
    return this.#save(row, values);
  }

  rename(row, name) {
    Object.values(this.tables)
      .flat()
      .flatMap(({ links = [] }) => links)
      .filter((link) => link.link_name === row.name)
      .forEach((link) => Object.assign(link, { link_name: name }));
    Object.assign(row, { name, customer_name: name });
  }

  delete(doctype, row) {
    this.tables[doctype] = this.tables[doctype].filter((entry) => entry !== row);
  }

  #list(doctype, query) {
    const fields = JSON.parse(query.get("fields"));
    const filters = JSON.parse(query.get("filters"));
    const own = filters.filter((filter) => filter.length === 3);
    const child = filters.filter((filter) => filter.length === 4);
    const rows = this.tables[doctype]
      .filter((row) => own.every(([name, , value]) => (row[name] ?? "") === value))
      .flatMap((row) => {
        const links = (row.links ?? []).filter((link) => child.every(([, name, , value]) => link[name] === value));
        return child.length > 0 ? links.map((link) => ({ ...row, customer: link.link_name })) : [row];
      });
    const names = fields.map((field) => field.split(" as ").pop());
    const page = Number(query.get("limit_page_length") ?? 20);
    const shown = page === 0 ? rows : rows.slice(0, page);
    return { status: 200, json: { data: shown.map((row) => Object.fromEntries(names.map((name) => [name, row[name] ?? null]))) } };
  }

  #refuses(doctype, row) {
    const phones = [row.phone, ...(row.phone_nos ?? []).map(({ phone }) => phone)].filter(Boolean);
    return (
      NEEDED[doctype].some((name) => !row[name]) ||
      (row.country && !COUNTRIES.some(({ name }) => name === row.country)) ||
      (row.links ?? []).some(({ link_name: name }) => !this.tables.Customer.some((customer) => customer.name === name)) ||
      phones.some((phone) => !/^[0-9 +_\-,.*#()]{1,20}$/.test(phone))
    );
  }

  #call(method, query, json) {
    if (method === "get_time_zone") {
      return { time_zone: this.zone };
    }
    if (method === "insert") {
      const { doctype, ...values } = json.doc;
      return this.#refuses(doctype, values) ? null : this.add(doctype, values);
    }
    const doctype = query.get("doctype") ?? json.doctype;
    const row = this.tables[doctype].find(({ name }) => name === (query.get("name") ?? json.name));
    if (method === "get") {
      return row;
    }
    return this.#refuses(doctype, { ...row, ...json.fieldname }) ? null : this.#save(row, json.fieldname);
  }

  answer({ method, path, query, headers, json }) {
    const { token } = this.account;
    if (headers.Authorization !== `token ${token.slice(0, 4)}:${token.slice(4)}`) {
      return { status: 401 };
    }
    const [, , kind, name] = path.split("/");
    if (kind === "resource" && method === "GET") {
      return this.#list(name, query);
    }
    const message = this.#call(name.replace("frappe.client.", ""), query, json);
    return message ? { status: 200, json: { message } } : { status: 417 };
  }
}

module.exports = { ErpNext };
