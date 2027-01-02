"use strict";

const STATUSES = ["New", "In progress", "On hold", "Closed"];
const TYPES = ["User story", "Phase", "Epic", "Task", "Bug"];
const LABELS = {
  subject: "Subject",
  description: "Description",
  status: "Status",
  assignee: "Assignee",
  startDate: "Start date",
  dueDate: "Finish date",
  version: "Target versions",
  parent: "Parent",
  scheduleManually: "Scheduling mode",
};
const PRIORITIES = ["Low", "Normal", "High", "Immediate"];
const EMPTY = {
  description: "",
  assignee: null,
  startDate: null,
  dueDate: null,
  scheduleManually: true,
  version: null,
  parent: null,
  priority: "Normal",
};
const FILTERS = {
  id: (item, values) => values.includes(String(item.id)),
  project: (item, values) => values.includes(String(item.project)),
  type: (item, values) => values.includes(String(TYPES.indexOf(item.type) + 1)),
  status: (item, values, operator) => operator === "*" || item.status !== "Closed",
  description: (item, [text]) => item.description.includes(text),
  subject: (item, [text]) => item.subject.includes(text),
  author: (item, values) => values.map(String).includes(String(item.author)),
  parent: (item, values) => values.includes(String(item.parent)),
};
const PEOPLE = { 1: "Sync", 2: "Anna Example", 3: "Bert Example" };

const missing = { status: 404, json: null };
const refused = (status) => ({ status, json: null });
const link = (path, id, title) => ({ href: id === null ? null : `/api/v3/${path}/${id}`, title });
const idOf = (target) => (target.href ? Number(target.href.split("/").pop()) : null);

function workingDay(date) {
  const day = new Date(`${date}T00:00:00Z`);
  const shift = { 0: 1, 6: 2 }[day.getUTCDay()] ?? 0;
  return new Date(day.getTime() + shift * 86_400_000).toISOString().slice(0, 10);
}

class OpenProject {
  /**
   * @param {() => string} clock
   * @param {{token: string, person: number}} account of the sync
   */
  constructor(clock, account) {
    Object.assign(this, { clock, account, projects: [], groups: [], items: [], versions: [], activities: [], files: [], next: 100 });
  }

  /**
   * @param {string} identifier
   * @param {{public: boolean, members: string[], blind: string[], types: string[]}} access members as the end of their
   *   link, such as users/7; blind: the members whose role shows no work packages; hidden: the account is no member
   */
  addProject(identifier, access) {
    const project = { id: this.projects.length + 1, identifier, createdAt: this.clock(), types: TYPES, blind: [], hidden: false, ...access };
    this.projects.push(project);
    return project;
  }

  #seen(id) {
    return this.projects.find((project) => project.id === id && !project.hidden);
  }

  addVersion(project, { name, startDate = null, endDate = null, status = "open", description = "" }) {
    this.next += 1;
    const version = { id: this.next, project: project.id, name, startDate, endDate, status, description, updatedAt: this.clock() };
    this.versions.push(version);
    return version;
  }

  changeVersion(version, fields) {
    return Object.assign(version, fields, { updatedAt: this.clock() });
  }

  add(project, { subject, status = "New", type = "User story", ...rest }, person) {
    const at = this.clock();
    this.next += 1;
    const item = { ...EMPTY, id: this.next, project: project.id, subject, status, type, author: person, lockVersion: 0, updatedAt: at, ...rest };
    this.items.push(item);
    this.#journal(item, person, [`Type set to ${type}`, `Subject set to ${subject}`, `Status set to ${status}`]);
    this.#schedule(item, person, true);
    return item;
  }

  /** The first child switches its parent to dates that follow from the children. */
  #schedule(item, person, moved) {
    const parent = this.items.find(({ id }) => id === item.parent);
    const children = this.items.filter((entry) => entry.parent === item.parent);
    if (!parent || (parent.scheduleManually && !(moved && children.length === 1))) {
      return;
    }
    const dates = children.flatMap(({ startDate, dueDate }) => [startDate, dueDate]).filter(Boolean).sort();
    this.change(parent, { scheduleManually: false, startDate: dates.at(0) ?? null, dueDate: dates.at(-1) ?? null }, person);
  }

  change(item, fields, person) {
    const changed = Object.entries(fields).filter(([field, value]) => item[field] !== value);
    if (changed.length > 0) {
      const lines = changed.map(([field, value]) => `${LABELS[field]} changed from ${item[field]} to ${value}`);
      Object.assign(item, fields, { lockVersion: item.lockVersion + 1, updatedAt: this.clock() });
      this.#journal(item, person, lines);
      this.#schedule(item, person, changed.some(([field]) => field === "parent"));
    }
    return item;
  }

  delete(entry) {
    this.items = this.items.filter((item) => item !== entry);
    this.versions = this.versions.filter((version) => version !== entry);
  }

  comments(item) {
    return this.activities.filter((entry) => entry.item === item.id && entry.comment).map((entry) => entry.comment);
  }

  say(item, comment, person, internal = false) {
    item.updatedAt = this.clock();
    return this.#journal(item, person, [], comment, internal);
  }

  attach(item, { name, bytes, description = "" }, person) {
    item.updatedAt = this.clock();
    const file = { id: this.files.length + 1, item: item.id, name, bytes: Buffer.from(bytes), description, person };
    this.files.push(file);
    return file;
  }

  #journal(item, person, lines, comment = "", internal = false) {
    const entry = { id: this.activities.length + 1, item: item.id, person, lines, comment, internal, at: this.clock() };
    this.activities.push(entry);
    return entry;
  }

  #shown(item) {
    return {
      _type: "WorkPackage",
      id: item.id,
      lockVersion: item.lockVersion,
      subject: item.subject,
      description: { raw: item.description },
      startDate: item.startDate,
      dueDate: item.dueDate,
      scheduleManually: item.scheduleManually,
      ignoreNonWorkingDays: false,
      updatedAt: item.updatedAt,
      _links: {
        project: link("projects", item.project),
        type: link("types", TYPES.indexOf(item.type) + 1, item.type),
        status: link("statuses", STATUSES.indexOf(item.status) + 1, item.status),
        author: link("users", item.author),
        assignee: link("users", item.assignee),
        parent: link("work_packages", item.parent),
        targetVersions: item.version === null ? [] : [link("versions", item.version)],
      },
    };
  }

  #shownVersion({ id, project, name, startDate, endDate, status, description, updatedAt }) {
    const _links = { definingProject: link("projects", project) };
    return { id, name, startDate, endDate, status, description: { raw: description }, updatedAt, _links };
  }

  #list(query, project = null) {
    const asked = Object.assign({}, ...JSON.parse(query.get("filters").replace('"me"', this.account.person)));
    if (asked.id?.values.some((id) => !this.items.some((item) => String(item.id) === id))) {
      return { status: 400, json: null };
    }
    const filters = Object.entries(asked);
    const wanted = this.items
      .filter((item) => project === null || item.project === project)
      .filter((item) => filters.every(([name, { operator, values }]) => FILTERS[name](item, values, operator)));
    if (query.get("sortBy") === '[["id","desc"]]') {
      wanted.reverse();
    }
    const size = Math.min(Number(query.get("pageSize")), this.pageSize ?? Infinity);
    const offset = Number(query.get("offset") ?? 1);
    const page = wanted.slice((offset - 1) * size, offset * size);
    return this.#collection(page.map((item) => this.#shown(item)), wanted.length);
  }

  #collection(elements, total = elements.length) {
    return { status: 200, json: { total, count: elements.length, _embedded: { elements } } };
  }

  #fields({ subject, description, startDate, dueDate, scheduleManually, ignoreNonWorkingDays, _links = {} }) {
    return {
      ...(scheduleManually === undefined ? {} : { scheduleManually }),
      ...(startDate === undefined ? {} : { startDate }),
      ...(subject === undefined ? {} : { subject }),
      ...(description === undefined ? {} : { description: description.raw }),
      ...(dueDate === undefined ? {} : { dueDate: dueDate && !ignoreNonWorkingDays ? workingDay(dueDate) : dueDate }),
      ...(_links.status ? { status: STATUSES[idOf(_links.status) - 1] } : {}),
      ...(_links.priority ? { priority: PRIORITIES[idOf(_links.priority) - 1] } : {}),
      ...(_links.assignee ? { assignee: idOf(_links.assignee) } : {}),
      ...(_links.parent ? { parent: idOf(_links.parent) } : {}),
      ...(_links.targetVersions ? { version: _links.targetVersions.length ? idOf(_links.targetVersions[0]) : null } : {}),
    };
  }

  /** @returns {{status: number, json: object|null, bytes?: Buffer}} */
  answer({ method, path, query, headers, json, body, forward }) {
    if (headers.Authorization !== `Basic ${Buffer.from(`apikey:${this.account.token}`).toString("base64")}`) {
      return refused(401);
    }
    const [, resource, id, child] = path.replace("/api/v3", "").split("/");
    const answers = {
      users: () => this.#person(id),
      statuses: () =>
        this.#collection(
          STATUSES.map((name, index) => ({ name, isClosed: name === "Closed", _links: { self: link("statuses", index + 1) } })),
        ),
      priorities: () => this.#collection(PRIORITIES.map((name, index) => ({ name, _links: { self: link("priorities", index + 1) } }))),
      projects: () => this.#project(id, child, { method, query, json }),
      memberships: () => this.#memberships(query),
      capabilities: () => this.#capabilities(query),
      principals: () => this.#groupsOf(query),
      versions: () => this.#version(Number(id), method, json),
      activities: () => this.#activity(Number(id), json),
      attachments: () => ({ status: forward ? 200 : 302, json: null, bytes: this.files.find((file) => file.id === Number(id)).bytes }),
      work_packages: () => (id ? this.#workPackage(Number(id), child, method, json, body) : this.#list(query)),
    };
    return answers[resource]();
  }

  #person(id) {
    if (id === "me") {
      return { status: 200, json: { id: this.account.person } };
    }
    return PEOPLE[id] ? { status: 200, json: { name: PEOPLE[id] } } : missing;
  }

  #memberships(query) {
    const { project: filter, group } = Object.assign({}, ...JSON.parse(query.get("filters")));
    const { members } = this.projects.find((entry) => filter.values.includes(String(entry.id)));
    const people = group ? this.groups.find(({ id }) => group.values.includes(String(id))).people : [];
    return this.#principals(members.filter((member) => !people.some((id) => member === `users/${id}`)));
  }

  #principals(members) {
    const principal = (member) => ({ href: `/api/v3/${member}`, title: PEOPLE[member.split("/").pop()] });
    return this.#collection(members.map((member) => ({ _links: { principal: principal(member) } })));
  }

  #capabilities(query) {
    const { context, action } = Object.assign({}, ...JSON.parse(query.get("filters")));
    const { public: open, members, blind } = this.#seen(Number(context.values[0].replace("w", "")));
    const everybody = Object.keys(PEOPLE).map((id) => `users/${id}`);
    const hidden = action.values.includes("work_packages/read") ? blind : [];
    const administrator = "users/9";
    return this.#principals([...new Set([administrator, ...members, ...(open ? everybody : [])])].filter((member) => !hidden.includes(member)));
  }

  /** A group brings its people into the project, and each of them is listed as a member too. */
  addGroup(project, name, people) {
    const group = { id: this.groups.length + 50, name, people };
    this.groups.push(group);
    project.members.push(`groups/${group.id}`, ...people.map((id) => `users/${id}`));
    return group;
  }

  #groupsOf(query) {
    const { member } = Object.assign({}, ...JSON.parse(query.get("filters")));
    const { members } = this.projects.find((entry) => member.values.includes(String(entry.id)));
    return this.#collection(this.groups.filter(({ id }) => members.includes(`groups/${id}`)).map(({ id, name }) => ({ id, name })));
  }

  #project(id, child, { method, query, json }) {
    const project = this.projects.find((entry) => !entry.hidden && (id === entry.identifier || id === String(entry.id)));
    if (!project) {
      return missing;
    }
    if (child === "types") {
      return this.#collection(project.types.map((name) => ({ name, _links: { self: link("types", TYPES.indexOf(name) + 1) } })));
    }
    if (child === "versions") {
      return this.#collection([...this.versions].map((version) => this.#shownVersion(version)));
    }
    if (child === "work_packages" && method === "GET") {
      return this.#list(query, project.id);
    }
    if (child === "work_packages") {
      const type = TYPES[idOf(json._links.type) - 1];
      return { status: 201, json: this.#shown(this.add(project, { type, ...this.#fields(json) }, this.account.person)) };
    }
    return { status: 200, json: { id: project.id, identifier: project.identifier, createdAt: project.createdAt, public: project.public } };
  }

  #version(id, method, json) {
    if (method === "POST") {
      return { status: 201, json: this.#shownVersion(this.addVersion({ id: idOf(json._links.definingProject) }, json)) };
    }
    const version = this.versions.find((entry) => entry.id === id);
    if (!version) {
      return missing;
    }
    if (method === "PATCH") {
      const { description = { raw: version.description }, ...fields } = json;
      this.changeVersion(version, { ...fields, description: description.raw });
    }
    return { status: 200, json: this.#shownVersion(version) };
  }

  #activity(id, json) {
    const activity = this.activities.find((entry) => entry.id === id);
    if (typeof json.comment !== "string" || activity.person !== this.account.person) {
      return refused(400);
    }
    activity.comment = json.comment;
    return { status: 200, json: {} };
  }

  #workPackage(id, child, method, json, body) {
    const item = this.items.find((entry) => entry.id === id && this.#seen(entry.project));
    if (!item) {
      return missing;
    }
    if (child === "attachments") {
      return method === "POST" ? this.#upload(item, body) : this.#attachments(item);
    }
    if (child === "activities" && method === "POST") {
      this.say(item, json.comment.raw, this.account.person);
      return { status: 201, json: {} };
    }
    if (child === "activities") {
      return this.#collection(this.activities.filter((entry) => entry.item === id).map(OpenProject.#shownActivity));
    }
    if (method === "PATCH") {
      if (json.lockVersion !== item.lockVersion) {
        return refused(409);
      }
      this.change(item, this.#fields(json), this.account.person);
    }
    return { status: 200, json: this.#shown(item) };
  }

  static #shownActivity({ id, at, comment, internal, lines, person }) {
    const details = lines.map((raw) => ({ raw }));
    return { id, createdAt: at, comment: { raw: comment }, internal, details, _links: { user: link("users", person) } };
  }

  async #upload(item, body) {
    const { fileName: name, description } = JSON.parse(body.get("metadata"));
    const bytes = Buffer.from(await body.get("file").arrayBuffer());
    this.attach(item, { name, bytes, description: description.raw }, this.account.person);
    return { status: 201, json: {} };
  }

  #attachments(item) {
    return this.#collection(
      this.files
        .filter((file) => file.item === item.id)
        .map(({ id, name, bytes, size = bytes.length, description, person }) => ({
          id,
          fileName: name,
          fileSize: size,
          description: { raw: description },
          _links: { author: link("users", person) },
        })),
    );
  }
}

module.exports = { OpenProject };
