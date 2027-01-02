"use strict";

const CAP = 20;
const FORMS = /^\/ocs\/v2\.php\/apps\/forms\/api\/v3\/forms(?:\/(\d+))?(\/submissions)?$/;

const reply = (data) => ({ status: 200, json: { ocs: { meta: { status: "ok" }, data } } });

class Cloud {
  /**
   * @param {() => Date} now
   * @param {{account: string, token: string}} settings
   */
  constructor(now, { account, token }) {
    Object.assign(this, { now, forms: [], numbers: 0, login: `Basic ${Buffer.from(`${account}:${token}`).toString("base64")}` });
  }

  /** @returns {object} a form a person made and shares with the account */
  form(changes = {}) {
    const id = this.forms.length + 1;
    const form = { id, hash: `hash${id}`, ownerId: "anna", title: "Ask us", description: "", questions: [], shared: true, submissions: [], ...changes };
    this.forms.push(form);
    return form;
  }

  /**
   * @param {object} form
   * @param {Record<string, string|string[]>} texts the answers by the name or the text of their question
   * @param {object} [changes]
   */
  submit(form, texts, changes = {}) {
    const id = (this.numbers += 1);
    const answers = Object.entries(texts).flatMap(([asked, given]) => {
      const { id: questionId } = form.questions.find(({ name, text }) => [name, text].includes(asked));
      return [given].flat().map((text, position) => ({ id: id * 100 + position, submissionId: id, questionId, text }));
    });
    const submission = { id, formId: form.id, userId: `anon-user-${id}`, answers, timestamp: Math.floor(this.now().getTime() / 1000), ...changes };
    form.submissions.push(submission);
    return submission;
  }

  answer({ method, path, query, headers }) {
    if (headers.Authorization !== this.login) {
      return { status: 401 };
    }
    if (headers["OCS-APIRequest"] !== "true" || method !== "GET") {
      return { status: 412 };
    }
    const [, id, answers] = FORMS.exec(path) ?? [];
    if (id === undefined) {
      const shared = this.forms.filter((form) => form.shared && query.get("type") === "shared");
      return reply(shared.map((form) => ({ id: form.id, hash: form.hash, title: form.title, partial: true })));
    }
    const form = this.forms.find((entry) => entry.id === Number(id) && entry.shared);
    if (!form) {
      return { status: 403 };
    }
    const { submissions, ...rest } = form;
    if (!answers) {
      return reply(rest);
    }
    const newest = [...submissions].sort((one, two) => two.timestamp - one.timestamp);
    const from = Number(query.get("offset"));
    const page = newest.slice(from, from + Math.min(CAP, Number(query.get("limit"))));
    return reply({ submissions: page, questions: form.questions, filteredSubmissionsCount: submissions.length });
  }
}

module.exports = { Cloud };
