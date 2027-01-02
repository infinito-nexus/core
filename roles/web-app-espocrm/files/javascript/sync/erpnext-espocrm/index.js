"use strict";

const { erpnext, refuses: refusesErpnext } = require("./erpnext");
const { espocrm, refuses: refusesEspocrm } = require("./espocrm");
const { NEW, match } = require("./match");
const { FIELDS, marker, merge } = require("./merge");
const { countryNames } = require("./values");

const KINDS = ["company", "contact"];
const NEEDED = ["erpnext.url", "erpnext.token", "espocrm.url", "espocrm.token", "types", "mark_key"];
const APPS = { left: "ERPNext", right: "EspoCRM" };
const OTHER = { left: "right", right: "left" };
const FIRST = { company: ["name"], contact: ["firstName", "lastName"] };
const WORDS = { firstName: "first name", lastName: "last name", postcode: "postal code" };
const REASONS = {
  number: "are claimed by more than one number",
  proof: "have a VAT number that is not theirs alone",
  words: "look like the same one and share no number",
};

const pick = (record, names) => Object.fromEntries(names.map((name) => [name, record[name]]));
const without = (record, names) => Object.fromEntries(Object.entries(record).filter(([name]) => !(name in names)));
const isEmpty = (record) => Object.keys(record).length === 0;
const wordOf = (name) => WORDS[name] ?? name;
const personWords = ({ values }, company) =>
  [["name", `${values.firstName} ${values.lastName}`.trim().toLowerCase()], ["mail", values.mail]]
    .filter(([, value]) => value)
    .map((word) => JSON.stringify([company, ...word]));

/** ERPNext makes the id of a contact from the name of the person, so the state holds a fingerprint of it. */
const keptAs = (kind, id, { mark }) => (kind === "contact" ? mark("id", id) : id);

/**
 * @param {{left: object, right: object, known?: Record<string, string>}} pair
 * @param {Function} mark
 * @returns {{left: object, right: object, known: Record<string, string>}} the pair; when the last address of a customer is
 *   gone from ERPNext, EspoCRM keeps it, and after a change there the whole address goes over like that of a new customer
 */
function keepAddress({ left, right, known = {} }, mark) {
  const isGone = !left.address && known.street && known.street !== mark("street", "");
  if (!isGone) {
    return { left, right, known };
  }
  const isChanged = FIELDS.company.some((field) => field !== "name" && known[field] && mark(field, right.values[field]) !== known[field]);
  return isChanged
    ? { left, right, known: { name: known.name } }
    : { left: { ...left, values: { ...right.values, name: left.values.name } }, right, known };
}

/**
 * Compares two entries that belong together.
 *
 * @param {string} kind
 * @param {{left: object, right: object, known?: Record<string, string>}} pair `known.address` is the mark of the main
 *   address of the last run, which a pair of the former version does not have; while it is not the mark of the present
 *   one, the address is dated from the entry of the customer too, where the choice of a main address is kept
 * @param {{countries: Set<string>, mark: Function}} rules
 * @returns {{writes: {left: object, right: object}, numbers: {left?: string, right?: string},
 *   refused: {left: object, right: object}, known: Record<string, string>, settled: boolean}}
 */
function compare(kind, pair, { countries, mark }) {
  const { left, right, known } = keepAddress(pair, mark);
  const address = left.address && mark("address", left.address);
  const chosen = address && known.name && address !== known.address;
  const dated = chosen ? { ...left, changed: Math.max(left.changed, left.times.name) } : left;
  const wanted = merge(FIELDS[kind], dated, right, known, mark);
  const refused = { left: refusesErpnext(kind, left, wanted.left, countries), right: refusesEspocrm(kind, wanted.right) };
  const writes = { left: without(wanted.left, refused.left), right: without(wanted.right, refused.right) };
  const numbers = {
    ...(left.number === right.id ? {} : { left: right.id }),
    ...(right.number === left.id ? {} : { right: left.id }),
  };
  const isOpen = (name) => name in refused.left || name in refused.right;
  const marks = FIELDS[kind].map((name) => [name, isOpen(name) ? known[name] : mark(name, wanted.left[name] ?? left.values[name])]);
  const after = Object.fromEntries([...marks, ["address", address]].filter(([, value]) => value));
  const same = [...FIELDS[kind], "address"].every((name) => after[name] === known[name]);
  return { writes, numbers, refused, known: after, settled: same && [writes.left, writes.right, numbers].every(isEmpty) };
}

module.exports = (helpers) => {
  const { PublicError } = helpers;

  function check(settings) {
    const missing = NEEDED.filter((path) => !path.split(".").reduce((value, part) => value?.[part], settings));
    if (missing.length > 0) {
      throw new PublicError(`Missing settings: ${missing.join(", ")}`);
    }
  }

  async function connect(settings) {
    const left = erpnext(helpers, settings.erpnext);
    const list = await left.countries();
    const right = espocrm(helpers, settings.espocrm, { types: settings.types, country: countryNames(list) });
    return { left, right, rules: { countries: new Set(list.map(({ name }) => name)), mark: marker(settings.mark_key) } };
  }

  async function read({ settings, state }) {
    const { left, right, rules } = await connect(settings);
    const found = { countries: rules.countries };
    for (const kind of KINDS) {
      const [lefts, rights, pairs] = await Promise.all([left.all(kind), right.all(kind), state.pairs(kind)]);
      found[kind] = { lefts, rights, pairs };
    }
    return found;
  }

  function planKind(kind, { joined, unclear, create }, rules) {
    const mark = (value) => rules.mark("id", value).slice(0, 8);
    const customer = (id) => (rules.persons.has(id) ? `private customer ${mark(id)}` : `customer ${id}`);
    const label = {
      left: ({ id, companies }) => (kind === "company" ? customer(id) : `contact ${mark(id)} of ${customer(companies[0])}`),
      right: ({ id }) => `${kind} ${id}`,
    };
    const created = ["left", "right"].flatMap((from) =>
      create[from].map((entry) => ({
        do: "create",
        kind,
        from,
        id: entry.id,
        companies: entry.companies,
        key: `create ${label[from](entry)}`,
        revision: rules.mark("values", JSON.stringify(entry.values)),
        text: `Create ${label[from](entry)} in ${APPS[OTHER[from]]}`,
      })),
    );
    const matched = joined.flatMap((pair) => {
      const { left, right, known } = pair;
      const names = `${label.left(left)} and ${label.right(right)}`;
      const { writes, numbers, refused, settled } = compare(kind, pair, rules);
      const moves = ["left", "right"].filter((side) => !isEmpty(writes[side]));
      const said = moves.map((side) => `${Object.keys(writes[side]).map(wordOf).join(", ")} to ${APPS[side]}`).join("; ");
      const action = {
        do: "match",
        kind,
        left: left.id,
        right: right.id,
        key: names,
        revision: rules.mark("writes", JSON.stringify([writes, numbers])),
        text: `${known ? "Bring to the same state" : "Join"} ${names}${said && `: ${said}`}`,
      };
      const refusals = [
        ["left", right],
        ["right", left],
      ].flatMap(([side, other]) =>
        Object.entries(refused[side]).map(([name, reason]) => ({
          key: `${names} ${name}`,
          revision: rules.mark(name, other.values[name]),
          text: `The ${wordOf(name)} of ${label[OTHER[side]](other)} does not go to ${APPS[side]}: ${reason}`,
          dry_run: true,
        })),
      );
      return [...(settled ? [] : [action]), ...refusals];
    });
    const listed = unclear.map(({ left, right, reason }) => {
      const names = [left && label.left(left), right && label.right(right)].filter(Boolean).join(" and ");
      const text =
        reason === "unknown"
          ? `The number in ${names} does not exist in ${APPS[left ? "right" : "left"]}`
          : `Not joined: ${names} ${REASONS[reason]}`;
      return { key: `unclear ${names}`, revision: reason, text, dry_run: true };
    });
    return [...matched, ...created, ...listed];
  }

  function plan(found, settings) {
    const persons = new Set(found.company.lefts.filter(({ person }) => person).map(({ id }) => id));
    const rules = { countries: found.countries, mark: marker(settings.mark_key), persons };
    const sameName = (entry) => ({ ...entry, able: true, words: [entry.values.name.toLowerCase()].filter(Boolean) });
    const companies = match(found.company.lefts.map(sameName), found.company.rights.map(sameName), found.company.pairs);

    const partner = new Map(companies.joined.map(({ left, right }) => [left.id, right.id]));
    const reachable = {
      left: new Set([...partner.keys(), ...companies.create.left.map(({ id }) => id)]),
      right: new Set([...partner.values(), ...companies.create.right.map(({ id }) => id)]),
    };
    const contact = (side, companyOf) => (entry) => {
      const own = entry.companies.filter((id) => reachable[side].has(id));
      const fresh = entry.fresh && own.length > 0;
      const words = own.map(companyOf).filter(Boolean).flatMap((company) => personWords(entry, company));
      return { ...entry, able: fresh, fresh, words, companies: own.length > 0 ? own : entry.companies };
    };
    const contacts = match(
      found.contact.lefts.map(contact("left", (id) => partner.get(id))),
      found.contact.rights.map(contact("right", (id) => id)),
      found.contact.pairs,
      (id) => keptAs("contact", id, rules),
    );
    return [...planKind("company", companies, rules), ...planKind("contact", contacts, rules)];
  }

  async function keep(state, kind, pair) {
    const former = (await state.pairs(kind)).filter(({ left, right }) => right === pair.right && left !== pair.left);
    for (const { left } of former) {
      await state.dropPair(kind, left);
    }
    await state.savePair(kind, pair);
  }

  const steps = {
    async match(apps, { kind, left: leftId, right: rightId }, { state, log }) {
      const [left, right, pairs] = await Promise.all([apps.left.one(kind, leftId), apps.right.one(kind, rightId), state.pairs(kind)]);
      if (!left || !right) {
        log(`one of two entries of the kind ${kind} is gone, so nothing is done`);
        return;
      }
      const { known } = pairs.find((pair) => pair.right === rightId) ?? {};
      const { writes, numbers, known: after } = compare(kind, { left, right, known }, apps.rules);
      await apps.left.write(kind, left, writes.left, numbers.left);
      await apps.right.write(kind, right, writes.right, numbers.right);
      await keep(state, kind, { left: keptAs(kind, leftId, apps.rules), right: rightId, known: after });
    },

    async create(apps, { kind, from, id, companies }, context) {
      const to = OTHER[from];
      const source = await apps[from].one(kind, id);
      if (!source || !["", NEW].includes(source.number)) {
        return;
      }
      const joined = kind === "contact" ? (await context.state.pairs("company")).find((pair) => companies.includes(pair[from])) : undefined;
      if (kind === "contact" && !joined) {
        context.log("a contact waits until its company is joined");
        return;
      }
      const wanted = { number: id, values: pick(source.values, FIRST[kind]), company: joined?.[to] };
      const made = (await apps[to].numbered(kind, id)) ?? (await apps[to].create(kind, wanted));
      await steps.match(apps, { kind, [from]: id, [to]: made }, context);
    },
  };

  const apply = async (action, context) => steps[action.do](await connect(context.settings), action, context);

  return { apply, check, plan, read };
};
