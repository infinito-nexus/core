"use strict";

const STORY = ["New", "Ready", "In progress", "Ready for test", "Done", "Archived"];
const TASK = ["New", "In progress", "Ready for test", "Closed", "Needs Info"];
const CLOSED = ["Done", "Archived", "Closed", "Rejected"];
const KINDS = {
  epics: { statuses: "epic_statuses", history: "epic", names: STORY.slice(0, 5) },
  userstories: { statuses: "us_statuses", history: "userstory", names: STORY },
  tasks: { statuses: "task_statuses", history: "task", names: TASK },
  issues: { statuses: "issue_statuses", history: "issue", names: [...TASK, "Rejected", "Postponed"] },
};
const EMPTY = { description: "", assigned_to: null, due_date: null, milestone: null, user_story: null };
const HISTORY = { assigned_to: { userstories: "assigned_users" } };
const MODULES = { is_backlog_activated: true, is_epics_activated: true, is_issues_activated: true };
const PEOPLE = { 1: "Sync", 12: "Anna Example", 13: "Bert Example", 14: "Carl Example" };
const VIEWS = ["view_project", "view_milestones", "view_epics", "view_us", "view_tasks", "view_issues"];
const SEES_ALL = 1;
const SEES_PART = 2;

const missing = { status: 404, json: null };
const refused = (status) => ({ status, json: null });

class Taiga {
  /**
   * @param {() => string} clock
   * @param {{token: string, person: number}} account of the sync
   */
  constructor(clock, account) {
    Object.assign(this, { clock, account, projects: [], items: [], sprints: [], entries: [], files: [], next: 500 });
  }

  /** @param {{is_private: boolean, members: {id: number}[]}} access */
  addProject(slug, access) {
    const id = this.projects.length + 1;
    const statuses = Object.values(KINDS).map(({ statuses: list, names }, kind) => [
      list,
      names.map((name, index) => ({ id: id * 1000 + kind * 100 + index, name, is_closed: CLOSED.includes(name) })),
    ]);
    const roles = [
      { id: SEES_ALL, permissions: VIEWS },
      { id: SEES_PART, permissions: ["view_us"] },
    ];
    const members = access.members.map((member) => ({ role: SEES_ALL, ...member }));
    const project = { id, slug, created_date: this.clock(), roles, ...MODULES, ...access, members, ...Object.fromEntries(statuses) };
    this.projects.push(project);
    return project;
  }

  addSprint(project, { name, estimated_start = "2026-01-05", estimated_finish = "2026-01-16" }, person) {
    this.next += 1;
    const sprint = { id: this.next, project: project.id, name, estimated_start, estimated_finish, closed: false, owner: person };
    this.sprints.push(Object.assign(sprint, { modified_date: this.clock() }));
    return sprint;
  }

  changeSprint(sprint, fields) {
    return Object.assign(sprint, fields, { modified_date: this.clock() });
  }

  add(project, { subject, status = "New", kind = "userstories", ...rest }, person) {
    this.next += 1;
    const number = { id: this.next, ref: this.next - 500, version: 1, created: this.clock(), epics: [] };
    const item = { ...EMPTY, ...number, kind, project: project.id, subject, status, owner: person, ...rest };
    this.items.push(item);
    return item;
  }

  change(item, fields, person, comment = "") {
    const changed = Object.entries(fields).filter(([field, value]) => item[field] !== value);
    if (changed.length === 0 && !comment) {
      return item;
    }
    const named = (field) => HISTORY[field]?.[item.kind] ?? field;
    const diff = Object.fromEntries(changed.map(([field, value]) => [named(field), [item[field], value]]));
    Object.assign(item, fields, { version: item.version + 1 });
    const id = `entry-${this.entries.length + 1}`;
    const user = { pk: person, name: PEOPLE[person] };
    this.entries.push({ id, item: item.id, version: item.version, created_at: this.clock(), diff, comment, user, delete_comment_date: null });
    return item;
  }

  delete(entry) {
    this.items = this.items.filter((item) => item !== entry);
    this.sprints = this.sprints.filter((sprint) => sprint !== entry);
  }

  comments(item) {
    return this.entries.filter((entry) => entry.item === item.id && entry.comment).map((entry) => entry.comment);
  }

  say(item, comment, person) {
    this.change(item, {}, person, comment);
    return this.entries.at(-1);
  }

  attach(item, { name, bytes, description = "" }, person) {
    const file = { id: this.files.length + 1, object_id: item.id, name, bytes: Buffer.from(bytes), description, owner: person };
    this.files.push(file);
    return file;
  }

  #status(item, by, value) {
    const project = this.projects.find((entry) => entry.id === item.project);
    return project[KINDS[item.kind].statuses].find((status) => status[by] === value);
  }

  #shown(item, detail) {
    const { created, epics, description, kind, status, ...rest } = item;
    return {
      ...rest,
      created_date: created,
      status: this.#status(item, "name", status).id,
      ...(kind === "userstories" ? { epics: epics.length ? epics.map((id) => ({ id })) : null } : {}),
      ...(detail ? { description } : {}),
      total_comments: this.entries.filter((entry) => entry.item === item.id && entry.comment && !entry.delete_comment_date).length,
      total_attachments: this.files.filter((file) => file.object_id === item.id).length,
    };
  }

  #fields(item, { version, comment, project, status, ...fields }) {
    return { ...fields, ...(status === undefined ? {} : { status: this.#status(item, "id", status).name }) };
  }

  /** @returns {{status: number, json: object|null, bytes?: Buffer}} */
  answer(call) {
    const { method, path, query, headers, json } = call;
    if (path.startsWith("/media/")) {
      return { status: 200, json: null, bytes: this.files.find((file) => file.id === Number(path.split("/").pop())).bytes };
    }
    if (headers.Authorization !== `Application ${this.account.token}`) {
      return refused(401);
    }
    const [, resource, id, child, other] = path.replace("/api/v1", "").split("/");
    if (resource === "users") {
      return { status: 200, json: id === "me" ? { id: this.account.person } : { full_name_display: PEOPLE[id] } };
    }
    if (resource === "projects") {
      const project = this.projects.find((entry) => entry.slug === query.get("slug"));
      return project ? { status: 200, json: project } : missing;
    }
    if (resource === "history") {
      return this.#history(Number(child), other, query, json);
    }
    if (resource === "milestones") {
      return this.#sprint(id, method, query, json);
    }
    if (id === "attachments") {
      return this.#attachments(child, call);
    }
    if (child === "related_userstories") {
      return this.#relate(Number(id), method === "POST" ? json.user_story : Number(other), method);
    }
    return this.#item(resource, id, method, query, json);
  }

  #history(item, step, query, json) {
    if (step !== "edit_comment") {
      return { status: 200, json: this.entries.filter((entry) => entry.item === item).reverse() };
    }
    const entry = this.entries.find(({ id }) => id === query.get("id"));
    if (entry.user.pk !== this.account.person) {
      return refused(403);
    }
    entry.comment = json.comment;
    return { status: 200, json: {} };
  }

  #sprint(id, method, query, json) {
    if (method === "POST") {
      const complete = json.name && json.estimated_start && json.estimated_finish;
      return complete ? { status: 201, json: this.addSprint({ id: json.project }, json, this.account.person) } : refused(400);
    }
    if (!id) {
      return { status: 200, json: this.sprints.filter((sprint) => String(sprint.project) === query.get("project")) };
    }
    const sprint = this.sprints.find((entry) => entry.id === Number(id));
    if (!sprint) {
      return missing;
    }
    return { status: 200, json: method === "PATCH" ? this.changeSprint(sprint, json) : sprint };
  }

  #relate(epic, story, method) {
    const item = this.items.find((entry) => entry.id === story);
    if (method === "DELETE" && !item.epics.includes(epic)) {
      return missing;
    }
    if (method === "POST" && item.epics.includes(epic)) {
      return refused(400);
    }
    item.epics = method === "POST" ? [...item.epics, epic] : item.epics.filter((id) => id !== epic);
    return { status: 200, json: {} };
  }

  async #attachments(id, { method, query, body }) {
    if (method === "POST") {
      const file = body.get("attached_file");
      const item = this.items.find((entry) => entry.id === Number(body.get("object_id")));
      const bytes = Buffer.from(await file.arrayBuffer());
      this.attach(item, { name: file.name, bytes, description: body.get("description") }, this.account.person);
      return { status: 201, json: {} };
    }
    const shown = ({ bytes, size = bytes.length, ...file }) => ({ ...file, size, url: `https://right.example/media/${file.id}` });
    if (id) {
      return { status: 200, json: shown(this.files.find((file) => file.id === Number(id))) };
    }
    return { status: 200, json: this.files.filter((file) => String(file.object_id) === query.get("object_id")).map(shown) };
  }

  #item(kind, id, method, query, json) {
    if (method === "POST") {
      const item = { kind, project: json.project };
      return { status: 201, json: this.#shown(this.add({ id: json.project }, { kind, ...this.#fields(item, json) }, this.account.person), true) };
    }
    if (!id) {
      const wanted = this.items.filter((item) => item.kind === kind && String(item.project) === query.get("project"));
      return { status: 200, json: wanted.map((item) => this.#shown(item, false)) };
    }
    const item = this.items.find((entry) => entry.kind === kind && entry.id === Number(id));
    if (!item) {
      return missing;
    }
    if (method === "PATCH") {
      const fields = this.#fields(item, json);
      const since = this.entries.filter((entry) => entry.item === item.id && entry.version > json.version);
      if (since.some(({ diff }) => Object.keys(fields).some((field) => field in diff))) {
        return refused(400);
      }
      this.change(item, fields, this.account.person, json.comment);
    }
    return { status: 200, json: this.#shown(item, true) };
  }
}

module.exports = { SEES_ALL, SEES_PART, Taiga };
