"use strict";

const { placeOf } = require("./kinds");

const PAGE_SIZE = 500;

const linked = (link) => (link?.href ? link.href.split("/").pop() : null);
const linkTo = (path, id) => ({ href: id === null ? null : `/api/v3/${path}/${id}` });

const PARENT = { label: "Parent", write: (value) => ({ _links: { parent: linkTo("work_packages", value) } }) };
const FIELDS = {
  title: { label: "Subject", write: (value) => ({ subject: value }) },
  text: { label: "Description", write: (value) => ({ description: { raw: value } }) },
  status: { label: "Status", write: (value, project) => ({ _links: { status: { href: project.statusLinks[value] } } }) },
  person: { label: "Assignee", write: (value) => ({ _links: { assignee: linkTo("users", value) } }) },
  due: { label: "Finish date", write: (value) => ({ dueDate: value, scheduleManually: true }) },
  sprint: { label: "Target versions", write: (value) => ({ _links: { targetVersions: value === null ? [] : [linkTo("versions", value)] } }) },
  epic: PARENT,
  story: PARENT,
};
const VERSION = { title: "name", start: "startDate", end: "endDate" };

const renamed = (fields) => Object.fromEntries(Object.entries(fields).map(([field, value]) => [VERSION[field], value]));

function body(project, fields) {
  const parts = Object.entries(fields).map(([field, value]) => FIELDS[field].write(value, project));
  return { ...Object.assign({}, ...parts), _links: Object.assign({}, ...parts.map((part) => part._links)) };
}

/**
 * @param {{request: Function}} helpers of the engine
 * @param {{url: string, token: string, types: Record<string, string>}} settings
 */
function openproject({ request }, { url, token, types }) {
  const headers = { Authorization: `Basic ${Buffer.from(`apikey:${token}`).toString("base64")}` };
  const call = async (path, options = {}) => (await request(`${url}/api/v3${path}`, { ...options, headers })).json;

  async function all(path, query = {}) {
    const found = [];
    for (let offset = 1; ; offset += 1) {
      const page = await call(`${path}?${new URLSearchParams({ ...query, offset, pageSize: PAGE_SIZE })}`);
      found.push(...page._embedded.elements);
      if (found.length >= page.total || page.count === 0) {
        return found;
      }
    }
  }

  const inProject = (id, ...rest) => ({ filters: JSON.stringify([{ project: { operator: "=", values: [id] } }, ...rest]) });

  const sprintItem = (entry) => ({
    id: String(entry.id),
    project: linked(entry._links.definingProject),
    label: `#${entry.id}`,
    url: `${url}/versions/${entry.id}`,
    stamp: entry.updatedAt,
    changedAt: entry.updatedAt,
    mine: true,
    closed: entry.status !== "open",
    note: entry.description.raw,
    title: entry.name,
    start: entry.startDate ?? null,
    end: entry.endDate ?? null,
  });

  function workPackageItem(entry, project) {
    const parent = linked(entry._links.parent);
    const above = (kind) => (project.kindOf.get(parent) === kind ? parent : null);
    return {
      id: String(entry.id),
      project: linked(entry._links.project),
      label: `#${entry.id}`,
      url: `${url}/work_packages/${entry.id}`,
      version: entry.lockVersion,
      stamp: `${entry.lockVersion} ${entry.updatedAt}`,
      changedAt: entry.updatedAt,
      mine: linked(entry._links.author) === project.me,
      title: entry.subject,
      text: entry.description.raw,
      status: entry._links.status.title,
      person: linked(entry._links.assignee),
      due: entry.dueDate ?? null,
      sprint: linked(entry._links.targetVersions[0]),
      epic: above("epic"),
      story: above("story"),
    };
  }

  async function read(identifier) {
    const found = await call(`/projects/${encodeURIComponent(identifier)}`);
    const id = String(found.id);
    const known = await all(`/projects/${id}/types`);
    const statuses = await all("/statuses");
    const people = (entries) => entries.map(({ _links }) => _links.principal).filter(({ href }) => href.includes("/users/"));
    const principals = people(await all("/memberships", inProject(id)));
    const context = { context: { operator: "=", values: [`w${id}`] } };
    const reading = { action: { operator: "=", values: ["work_packages/read"] } };
    const readers = new Set(people(await all("/capabilities", { filters: JSON.stringify([context, reading]) })).map(linked));
    const me = String((await call("/users/me")).id);
    const members = principals.map(linked).filter((member) => member !== me);
    const typeOf = (kind) => known.find((type) => type.name === types[kind])?._links.self.href;
    const kinds = Object.keys(types).filter(typeOf);
    const closed = statuses.filter((status) => status.isClosed).map((status) => status.name);
    const perKind = (value) => Object.fromEntries(kinds.map((kind) => [kind, value]));
    const project = {
      id,
      place: placeOf(id, found.createdAt),
      me,
      private: !found.public,
      members,
      readers: members.filter((member) => readers.has(member)),
      limited: [],
      names: new Map(principals.map((principal) => [linked(principal), principal.title])),
      typeLinks: Object.fromEntries(kinds.map((kind) => [kind, typeOf(kind)])),
      statusLinks: Object.fromEntries(statuses.map((status) => [status.name, status._links.self.href])),
      statuses: perKind(statuses.map((status) => status.name)),
      closing: perKind(closed),
      kindOf: new Map(),
      items: Object.fromEntries(kinds.map((kind) => [kind, []])),
    };
    const kindByType = new Map(kinds.map((kind) => [linked({ href: typeOf(kind) }), kind]));
    const entries = await all("/work_packages", {
      includeSubprojects: false,
      ...inProject(id, { type: { operator: "=", values: [...kindByType.keys()] } }, { status: { operator: "*", values: [] } }),
    });
    const own = entries.filter(({ _links }) => linked(_links.project) === id);
    own.forEach((entry) => project.kindOf.set(String(entry.id), kindByType.get(linked(entry._links.type))));
    own.forEach((entry) => project.items[project.kindOf.get(String(entry.id))].push(workPackageItem(entry, project)));
    const versions = await all(`/projects/${id}/versions`);
    project.items.sprint = versions.filter(({ _links }) => linked(_links.definingProject) === id).map(sprintItem);
    return project;
  }

  const get = async (project, kind, id) =>
    kind === "sprint" ? sprintItem(await call(`/versions/${id}`)) : workPackageItem(await call(`/work_packages/${id}`), project);

  const change = async (id, json) => call(`/work_packages/${id}`, { method: "PATCH", json });

  /** OpenProject moves a date on a day off to the next working day without saying so. */
  async function onTheDay(entry, due) {
    if (!due || entry.dueDate === due) {
      return entry;
    }
    return change(entry.id, { ...FIELDS.due.write(due), ignoreNonWorkingDays: true, lockVersion: entry.lockVersion });
  }

  /** The first child makes OpenProject replace the dates of its parent by dates that follow from the children. */
  async function below(parent, write) {
    if (!parent) {
      return write();
    }
    const path = `/work_packages/${parent}`;
    const { scheduleManually, startDate, dueDate, ignoreNonWorkingDays } = await call(path);
    const saved = await write();
    const after = scheduleManually ? await call(path) : null;
    if (after?.scheduleManually === false) {
      await change(parent, { scheduleManually, startDate, dueDate, ignoreNonWorkingDays, lockVersion: after.lockVersion });
    }
    return saved;
  }

  async function create(project, kind, fields) {
    if (kind === "sprint") {
      const json = { ...renamed(fields), _links: { definingProject: linkTo("projects", project.id) } };
      return sprintItem(await call("/versions", { method: "POST", json }));
    }
    const json = body(project, fields);
    json._links.type = { href: project.typeLinks[kind] };
    const post = () => call(`/projects/${project.id}/work_packages`, { method: "POST", json });
    const made = await onTheDay(await below(fields.epic ?? fields.story, post), fields.due);
    project.kindOf.set(String(made.id), kind);
    return workPackageItem(made, project);
  }

  async function update(project, kind, { id, version }, fields) {
    if (kind === "sprint") {
      return sprintItem(await call(`/versions/${id}`, { method: "PATCH", json: renamed(fields) }));
    }
    const saved = await below(fields.epic ?? fields.story, () => change(id, { ...body(project, fields), lockVersion: version }));
    return workPackageItem(await onTheDay(saved, fields.due), project);
  }

  async function close(project, kind, { id }) {
    const item = await get(project, kind, id);
    if (kind === "sprint" && !item.closed) {
      await call(`/versions/${id}`, { method: "PATCH", json: { status: "closed" } });
    }
    if (kind !== "sprint" && !project.closing[kind].includes(item.status)) {
      await update(project, kind, item, { status: project.closing[kind][0] });
    }
  }

  const activities = async (id) => (await call(`/work_packages/${id}/activities`))._embedded.elements;

  /** @returns {Promise<string>} when the field changed last; OpenProject names a field only by its English label */
  async function changedAt(project, kind, entry, field) {
    if (kind === "sprint") {
      return entry.changedAt;
    }
    const { label } = FIELDS[field];
    const times = (await activities(entry.id))
      .filter((activity) => activity.details.some(({ raw }) => raw.startsWith(`${label} `)))
      .map((activity) => activity.createdAt)
      .sort();
    return times.at(-1) ?? entry.changedAt;
  }

  async function writer(project, id) {
    if (!project.names.has(id)) {
      const person = await call(`/users/${id}`).catch((error) => {
        if (error.status === 404) {
          return { name: `Person ${id}` };
        }
        throw error;
      });
      project.names.set(id, person.name);
    }
    return project.names.get(id);
  }

  async function talk(project, kind, { id }) {
    const comments = [];
    for (const activity of (await activities(id)).filter((entry) => entry.comment.raw && !entry.internal)) {
      const person = linked(activity._links.user);
      comments.push({ id: String(activity.id), mine: person === project.me, text: activity.comment.raw, writer: await writer(project, person) });
    }
    const files = [];
    for (const file of (await call(`/work_packages/${id}/attachments`))._embedded.elements) {
      const person = linked(file._links.author);
      files.push({
        id: String(file.id),
        mine: person === project.me,
        text: file.description.raw,
        writer: await writer(project, person),
        name: file.fileName,
        size: file.fileSize,
      });
    }
    return { comments, files };
  }

  /** A version has no comments, so its description keeps what is said about it. */
  async function comment(project, kind, item, text) {
    if (kind === "sprint") {
      const { note } = await get(project, kind, item.id);
      if (!note.includes(text)) {
        await call(`/versions/${item.id}`, { method: "PATCH", json: { description: { raw: `${note}\n\n${text}`.trim() } } });
      }
      return;
    }
    const said = (await activities(item.id)).some(
      (activity) => linked(activity._links.user) === project.me && activity.comment.raw === text,
    );
    if (!said) {
      await call(`/work_packages/${item.id}/activities`, { method: "POST", json: { comment: { raw: text } } });
    }
  }

  const rewrite = (project, kind, item, id, text) => call(`/activities/${id}`, { method: "PATCH", json: { comment: text } });

  /** With an object store behind it, OpenProject answers with the address of the file there. */
  async function download(project, kind, { id }) {
    const options = { headers: { ...headers, Accept: "*/*" }, forward: true, secretPath: true };
    return (await request(`${url}/api/v3/attachments/${id}/content`, options)).bytes;
  }

  async function upload(project, kind, { id }, { name, text, bytes }) {
    const form = new FormData();
    form.set("metadata", JSON.stringify({ fileName: name, description: { raw: text } }));
    form.set("file", new Blob([bytes]), name);
    await call(`/work_packages/${id}/attachments`, { method: "POST", body: form });
  }

  return { changedAt, close, comment, create, download, get, read, rewrite, talk, update, upload };
}

module.exports = { openproject };
