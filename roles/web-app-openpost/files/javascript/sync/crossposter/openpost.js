"use strict";

const { statSync } = require("node:fs");
const { basename } = require("node:path");

const { NETWORKS } = require("./adapt");

const API = "/api/v1";
const PUBLIC_MEDIA_POLLS = 24;
const PUBLIC_MEDIA_POLL_SECONDS = 5;
const ANALYSED = ["ready", "failed"];
const SHOWN_CHARACTERS = 300;

const destination = (id, slug, platform, settings) => ({ id: String(id), slug: slug || "", platform, settings: settings ?? {} });

function members(name, { accounts, sets }) {
  const chosen = sets.find((set) => set.name === name);
  if (!chosen) {
    return { found: [], problems: [`social set '${name}' does not exist`], ofSet: false };
  }
  const slugs = new Map(accounts.map(({ id, slug }) => [String(id), slug]));
  const found = (chosen.accounts ?? []).map((entry) =>
    destination(entry.social_account_id, slugs.get(String(entry.social_account_id)), entry.platform, entry.default_settings),
  );
  return { found, problems: found.length ? [] : [`social set '${name}' holds no connected account`], ofSet: true };
}

function named(wanted, { accounts }) {
  const bySlug = new Map(accounts.map((account) => [account.slug, account]));
  const missing = wanted.filter((slug) => !bySlug.has(slug));
  const found = wanted.filter((slug) => bySlug.has(slug)).map((slug) => destination(bySlug.get(slug).id, slug, bySlug.get(slug).platform));
  return { found, problems: missing.length ? [`accounts ${missing.join(", ")} are not connected`] : [], ofSet: false };
}

/**
 * @param {{accounts?: string[], social_set?: string}} targets of a route
 * @param {{accounts: object[], sets: object[]}} desk what OpenPost has connected
 * @returns {{connected: object[], problem: string, ofSet: boolean}} the accounts that can get posts, what is wrong with
 *   the others, and whether that is up to the editors, who may change the members of a social set at any time
 */
function destinations(targets, desk) {
  const { found, problems, ofSet } = targets.social_set ? members(targets.social_set, desk) : named(targets.accounts, desk);
  const strange = found.map(({ platform }) => platform).filter((platform) => !NETWORKS.includes(platform));
  if (strange.length) {
    problems.push(`the crossposter has no text rules for ${[...new Set(strange)].sort().join(", ")}`);
  }
  return { connected: found.filter(({ platform }) => NETWORKS.includes(platform)), problem: problems.join("; "), ofSet };
}

function publishable({ public_url_checked_at, public_url_ready, mime_type, analysis_status }) {
  const analysed = !(mime_type || "").startsWith("video/") || ANALYSED.includes(analysis_status);
  return Boolean(public_url_checked_at && public_url_ready) && analysed;
}

/**
 * @param {{url: string, token: string, workspace: string}} access
 * @param {object} helpers of the engine
 */
function openpost({ url, token, workspace }, { PublicError, request, sleep, upload }) {
  const base = new URL(url).origin;
  const credentials = { Authorization: `Bearer ${token}` };

  async function call(method, path, json, headers = {}) {
    try {
      return (await request(`${base}${API}${path}`, { method, json, headers: { ...credentials, ...headers } })).json;
    } catch (error) {
      const { status, transient, answer } = error;
      const reason = answer ? `${error.message}: ${answer.slice(0, SHOWN_CHARACTERS)}` : error.message;
      throw error instanceof PublicError ? Object.assign(new PublicError(reason), { status, transient, headers: error.headers }) : error;
    }
  }

  const publication = (id) => call("GET", `/publications/${id}`);

  return {
    publication,

    async desk() {
      const [accounts, sets] = [await call("GET", `/accounts?workspace_id=${workspace}`), await call("GET", `/social-sets?workspace_id=${workspace}`)];
      return { accounts: accounts ?? [], sets: sets ?? [] };
    },

    /** @returns {Promise<string>} the id of the medium, that of an earlier upload when OpenPost knows the file already */
    async upload(source, mime) {
      const session = await call("POST", "/media/upload-session", {
        workspace_id: workspace,
        filename: basename(source),
        mime_type: mime,
        size: statSync(source).size,
      });
      const target = new URL(session.upload.url, base);
      const headers = { ...session.upload.headers, ...(target.origin === base ? credentials : {}) };
      await upload(target.href, { source, method: session.upload.method, headers });
      const complete = new URL(session.complete_url, base).pathname.slice(API.length);
      return String((await call("POST", complete, { workspace_id: workspace })).id);
    },

    create: ({ id, settings }, { title, text, profile }, media, key, metadata) =>
      call(
        "POST",
        "/publications",
        {
          workspace_id: workspace,
          metadata,
          title,
          content_profile: profile,
          source_text: text,
          social_account_ids: [id],
          renditions: [{ social_account_id: id, settings }],
          media,
        },
        { "Idempotency-Key": key },
      ),

    async awaitMedia(id) {
      for (let poll = 0; poll < PUBLIC_MEDIA_POLLS; poll += 1) {
        await call("POST", `/publications/${id}/validate`);
        const { media } = await publication(id);
        if ((media ?? []).every(publishable)) {
          return;
        }
        await sleep(PUBLIC_MEDIA_POLL_SECONDS);
      }
      throw Object.assign(new PublicError("OpenPost has not confirmed the public media URLs or video analysis yet"), { transient: true });
    },

    publishNow: ({ id, revision }) => call("POST", `/publications/${id}/publish-now`, { expected_revision: revision }),
  };
}

module.exports = { destinations, openpost, publishable };
