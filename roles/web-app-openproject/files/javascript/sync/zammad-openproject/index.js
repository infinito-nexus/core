"use strict";

const { openproject } = require("./openproject");
const { zammad } = require("./zammad");

const KIND = "ticket";
const NEEDED = ["openproject.url", "openproject.token", "zammad.url", "zammad.token", "zammad.states", "zammad.groups", "type", "priorities", "rules"];

const linkTo = (settings, ticket) => `(${settings.zammad.url}/#ticket/zoom/${ticket})`;
const noteAbout = (settings, workPackage) => `The work package ${settings.openproject.url}/work_packages/${workPackage} is closed.`;

module.exports = (helpers) => {
  const { PublicError } = helpers;
  const connect = (settings) => ({ target: openproject(helpers, settings.openproject), source: zammad(helpers, settings.zammad) });

  function check(settings) {
    const missing = NEEDED.filter((path) => !path.split(".").reduce((value, part) => value?.[part], settings));
    if (missing.length > 0) {
      throw new PublicError(`Missing settings: ${missing.join(", ")}`);
    }
    if (settings.rules.some(({ project, tag, group }) => !project || !(tag || group))) {
      throw new PublicError("Every rule needs a project and a tag or a group");
    }
    const unknown = settings.rules.filter(({ group }) => group && !settings.zammad.groups[group]);
    if (unknown.length > 0) {
      throw new PublicError(`Zammad has no group ${unknown.map(({ group }) => group).join(", ")}`);
    }
  }

  async function read({ settings, state }) {
    const { source, target } = connect(settings);
    const pairs = await state.pairs(KIND);
    const names = [...new Set(settings.rules.map((rule) => rule.project))];
    const projects = new Map();
    const failed = [];
    for (const name of names) {
      await target.project(name, settings.type).then(
        (project) => projects.set(name, project),
        (error) => failed.push({ name, error }),
      );
    }
    if (names.length > 0 && failed.length === names.length) {
      throw failed[0].error;
    }
    const seen = new Set(pairs.map(({ left }) => left));
    const tickets = [];
    for (const rule of settings.rules) {
      const fresh = (await source.open(rule)).filter(({ id }) => !seen.has(id));
      fresh.forEach(({ id }) => seen.add(id));
      const project = projects.get(rule.project);
      tickets.push(...(project ? fresh.map((ticket) => ({ ...ticket, project })) : []));
    }
    const closed = await target.closed();
    return { failed, tickets, changed: pairs.filter(({ right, known }) => closed.has(right) && closed.get(right) !== known.closed) };
  }

  function planTicket({ id, number, title, priority, project }, { priorities }) {
    const key = `ticket ${id}`;
    if (project.public) {
      const text = `Ticket ${number} stays in Zammad, because everybody can read the project ${project.name}`;
      return { key, revision: "public", text, dry_run: true };
    }
    const wanted = priorities.find((entry) => entry.zammad === priority)?.openproject;
    const remark = wanted ? "" : `, with the default priority, because ${priority} has no entry`;
    const text = `Create a work package in ${project.name} for ticket ${number}${remark}`;
    return { do: "create", key, revision: `${project.id} ${priority}`, text, ticket: id, number, title, priority: wanted, project };
  }

  function planChange({ left, right, known }) {
    const action = { key: `work package ${right}`, revision: `${known.notes} ${known.closed}`, ticket: left, workPackage: right, known };
    return known.closed
      ? { ...action, do: "reopen", text: `Remember that work package ${right} is open again` }
      : { ...action, do: "tell", text: `Note in ticket ${known.number} that work package ${right} is closed` };
  }

  const planFailure = ({ name, error }) => ({
    do: "fail",
    key: `project ${name}`,
    revision: "",
    text: `Project ${name} cannot be read`,
    error,
  });

  const plan = ({ failed, tickets, changed }, settings) => [
    ...failed.map(planFailure),
    ...tickets.map((ticket) => planTicket(ticket, settings)),
    ...changed.map(planChange),
  ];

  const keep = (state, ticket, workPackage, known) => state.savePair(KIND, { left: ticket, right: workPackage, known });

  const steps = {
    async create({ ticket, number, title, priority, project }, { settings, state }) {
      const { target } = connect(settings);
      const link = linkTo(settings, ticket);
      const priorityAddress = priority && (await target.priorities())[priority];
      if (priority && !priorityAddress) {
        throw new PublicError(`OpenProject has no priority ${priority}`);
      }
      const made =
        (await target.find(project.id, link)) ??
        (await target.create(project, { subject: title, description: `[Ticket ${number}]${link}`, priority: priorityAddress }));
      await keep(state, ticket, made, { number, closed: false, notes: 0 });
    },

    async tell({ ticket, workPackage, known }, { settings, state, log }) {
      const { source } = connect(settings);
      const text = noteAbout(settings, workPackage);
      try {
        if ((await source.told(ticket, text)) <= known.notes) {
          await source.tell(ticket, text);
        }
      } catch (error) {
        if (error.status !== 404) {
          throw error;
        }
        log(`ticket ${known.number} is gone, so nobody is told about work package ${workPackage}`);
      }
      await keep(state, ticket, workPackage, { ...known, closed: true, notes: known.notes + 1 });
    },

    reopen: ({ ticket, workPackage, known }, { state }) => keep(state, ticket, workPackage, { ...known, closed: false }),

    async fail({ error }) {
      throw error;
    },
  };

  return { apply: (action, context) => steps[action.do](action, context), check, plan, read };
};
