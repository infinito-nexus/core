"use strict";

const { isEmpty, placeOf } = require("./kinds");

const KINDS = {
  sprint: { path: "milestones", right: "view_milestones", module: "is_backlog_activated" },
  epic: { path: "epics", history: "epic", statuses: "epic_statuses", page: "epic", right: "view_epics", module: "is_epics_activated" },
  story: { path: "userstories", history: "userstory", statuses: "us_statuses", page: "us", right: "view_us" },
  task: { path: "tasks", history: "task", statuses: "task_statuses", page: "task", right: "view_tasks" },
  issue: { path: "issues", history: "issue", statuses: "issue_statuses", page: "issue", right: "view_issues", module: "is_issues_activated" },
};
const SPRINT = { title: "name", start: "estimated_start", end: "estimated_finish" };
const FIELDS = {
  title: { history: ["subject"], write: (value) => ({ subject: value }) },
  text: { history: ["description"], write: (value) => ({ description: value }) },
  status: { history: ["status"], write: (value, project, kind) => ({ status: project.statusIds[kind][value] }) },
  person: { history: ["assigned_to", "assigned_users"], write: (value) => ({ assigned_to: value && Number(value) }) },
  due: { history: ["due_date"], write: (value) => ({ due_date: value }) },
  sprint: { history: ["milestone"], write: (value) => ({ milestone: value && Number(value) }) },
  story: { history: ["user_story"], write: (value) => ({ user_story: value && Number(value) }) },
  epic: { history: [] },
};

const idOf = (value) => (value === null || value === undefined ? null : String(value));

/**
 * @param {{request: Function}} helpers of the engine
 * @param {{url: string, token: string}} settings
 */
function taiga({ request }, { url, token }) {
  const headers = { Authorization: `Application ${token}`, "x-disable-pagination": "True" };
  const call = async (path, options = {}) => (await request(`${url}/api/v1${path}`, { ...options, headers })).json;

  const sprintItem = (entry) => ({
    id: String(entry.id),
    label: `#${entry.id}`,
    stamp: entry.modified_date,
    changedAt: entry.modified_date,
    title: entry.name,
    start: entry.estimated_start,
    end: entry.estimated_finish,
  });

  function epicsOf(entry, project) {
    const epics = (entry.epics ?? []).map(({ id }) => String(id));
    const synced = project.epicOf.get(String(entry.id));
    return { epics, epic: epics.includes(synced) ? synced : (epics[0] ?? null) };
  }

  const ticketItem = (entry, project, kind) => ({
    id: String(entry.id),
    label: `#${entry.ref}`,
    url: `${url}/project/${project.slug}/${KINDS[kind].page}/${entry.ref}`,
    version: entry.version,
    stamp: `${entry.version} ${entry.total_comments} ${entry.total_attachments}`,
    changedAt: entry.created_date,
    title: entry.subject,
    text: entry.description,
    status: project.statusNames[kind][entry.status],
    person: idOf(entry.assigned_to),
    due: entry.due_date ?? null,
    sprint: idOf(entry.milestone),
    story: idOf(entry.user_story),
    ...epicsOf(entry, project),
  });

  const item = (entry, project, kind) => ({
    ...(kind === "sprint" ? sprintItem(entry) : ticketItem(entry, project, kind)),
    project: idOf(entry.project),
    mine: idOf(entry.owner) === project.me,
  });

  const body = (project, kind, fields) =>
    Object.assign(
      {},
      ...Object.entries(fields).map(([field, value]) =>
        kind === "sprint" ? { [SPRINT[field]]: value } : FIELDS[field].write(value, project, kind),
      ),
    );

  /**
   * @param {string} slug
   * @param {Map<string, string>} epicOf per user story the epic that was synced, because Taiga knows several
   */
  async function read(slug, epicOf) {
    const found = await call(`/projects/by_slug?slug=${encodeURIComponent(slug)}`);
    const kinds = Object.keys(KINDS).filter((kind) => !KINDS[kind].module || found[KINDS[kind].module]);
    const rightsOf = new Map(found.roles.map(({ id, permissions }) => [id, permissions ?? []]));
    const seesAll = ({ role }) => kinds.every((kind) => rightsOf.get(role)?.includes(KINDS[kind].right));
    const perKind = (work) =>
      Object.fromEntries(kinds.filter((kind) => KINDS[kind].statuses).map((kind) => [kind, work(found[KINDS[kind].statuses])]));
    const me = String((await call("/users/me")).id);
    const people = (members) => members.map(({ id }) => String(id)).filter((id) => id !== me);
    const project = {
      id: String(found.id),
      place: placeOf(found.id, found.created_date),
      slug,
      me,
      epicOf,
      private: found.is_private,
      members: people(found.members),
      readers: people(found.members),
      limited: people(found.members.filter((member) => !seesAll(member))),
      statuses: perKind((statuses) => statuses.map(({ name }) => name)),
      statusIds: perKind((statuses) => Object.fromEntries(statuses.map(({ id, name }) => [name, id]))),
      statusNames: perKind((statuses) => Object.fromEntries(statuses.map(({ id, name }) => [id, name]))),
      closing: perKind((statuses) => statuses.filter((status) => status.is_closed).map(({ name }) => name)),
      items: {},
    };
    for (const kind of kinds) {
      const entries = await call(`/${KINDS[kind].path}?project=${project.id}`);
      project.items[kind] = entries.map((entry) => item(entry, project, kind));
    }
    return project;
  }

  const get = async (project, kind, id) => item(await call(`/${KINDS[kind].path}/${id}`), project, kind);

  const change = (kind, id, json) => call(`/${KINDS[kind].path}/${id}`, { method: "PATCH", json });

  /** Taiga refuses to add an epic the user story has already. */
  async function putBelow(project, { id, epic: before, epics }, epic) {
    if (before) {
      await call(`/epics/${before}/related_userstories/${id}`, { method: "DELETE" });
    }
    if (epic && !epics.includes(epic)) {
      const json = { epic: Number(epic), user_story: Number(id) };
      await call(`/epics/${epic}/related_userstories`, { method: "POST", json });
    }
    project.epicOf.set(id, epic);
  }

  async function create(project, kind, { epic, ...fields }) {
    const json = { project: Number(project.id), ...body(project, kind, fields) };
    const made = await call(`/${KINDS[kind].path}`, { method: "POST", json });
    if (epic) {
      await putBelow(project, { id: String(made.id), epic: null, epics: [] }, epic);
    }
    return get(project, kind, made.id);
  }

  async function update(project, kind, item, { epic, ...fields }) {
    if (!isEmpty(fields)) {
      await change(kind, item.id, { ...body(project, kind, fields), version: item.version });
    }
    if (epic !== undefined) {
      await putBelow(project, item, epic);
    }
    return get(project, kind, item.id);
  }

  /** @param {string} from the application the counterpart was deleted in */
  async function close(project, kind, { id }, from) {
    const now = await get(project, kind, id);
    if (kind === "sprint") {
      const mark = ` (deleted in ${from})`;
      const name = now.title.endsWith(mark) ? now.title : now.title + mark;
      await change(kind, id, { closed: true, name });
    } else if (!project.closing[kind].includes(now.status)) {
      await update(project, kind, now, { status: project.closing[kind][0] });
    }
  }

  const history = (kind, id) => call(`/history/${KINDS[kind].history}/${id}`);

  /** @returns {Promise<string>} when the field changed last; Taiga gives no time for the epic of a user story */
  async function changedAt(project, kind, entry, field) {
    if (kind === "sprint") {
      return entry.changedAt;
    }
    const times = (await history(kind, entry.id))
      .filter(({ diff }) => FIELDS[field].history.some((name) => Object.hasOwn(diff, name)))
      .map((change) => change.created_at)
      .sort();
    return times.at(-1) ?? entry.changedAt;
  }

  async function talk(project, kind, { id }) {
    const comments = (await history(kind, id))
      .filter((entry) => entry.comment)
      .map((entry) => ({
        id: entry.id,
        mine: idOf(entry.user.pk) === project.me,
        deleted: Boolean(entry.delete_comment_date),
        text: entry.comment,
        writer: entry.user.name,
      }));
    const files = (await call(`/${KINDS[kind].path}/attachments?project=${project.id}&object_id=${id}`)).map((file) => ({
      id: String(file.id),
      mine: idOf(file.owner) === project.me,
      text: file.description,
      writer: file.owner === null ? "A former member" : undefined,
      person: idOf(file.owner),
      name: file.name,
      size: file.size,
    }));
    for (const file of files.filter(({ mine, writer }) => !mine && !writer)) {
      file.writer = (await call(`/users/${file.person}`)).full_name_display;
    }
    return { comments, files };
  }

  /** A sprint of Taiga has no place for words, so nothing is said there. */
  async function comment(project, kind, { id }, text) {
    if (kind === "sprint") {
      return;
    }
    const said = (await history(kind, id)).some((entry) => idOf(entry.user.pk) === project.me && entry.comment === text);
    if (!said) {
      const { version } = await get(project, kind, id);
      await change(kind, id, { comment: text, version });
    }
  }

  const rewrite = (project, kind, item, id, text) =>
    call(`/history/${KINDS[kind].history}/${item.id}/edit_comment?id=${id}`, { method: "POST", json: { comment: text } });

  /** The address of a file is signed and soon out of date, so it is asked for right before. */
  async function download(project, kind, { id }) {
    const { url: address } = await call(`/${KINDS[kind].path}/attachments/${id}`);
    return (await request(address, { headers: { Accept: "*/*" }, secretPath: true })).bytes;
  }

  async function upload(project, kind, { id }, { name, text, bytes }) {
    const form = new FormData();
    form.set("project", project.id);
    form.set("object_id", id);
    form.set("description", text);
    form.set("attached_file", new Blob([bytes]), name);
    await call(`/${KINDS[kind].path}/attachments`, { method: "POST", body: form });
  }

  return { changedAt, close, comment, create, download, get, read, rewrite, talk, update, upload };
}

module.exports = { taiga };
