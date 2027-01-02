const { randomBytes } = require("node:crypto");

const { test, expect } = require("@playwright/test");

const { api } = require("./_shared");
const { decodeDotenvQuotedValue, gotoOnion, inAppLogout } = require("./personas");
const { resolveTimeout } = require("./timeouts");

const RUN_MS = 180_000;
const CURL = "curl -sS --fail --max-time 10 --output /dev/null";

const enabled = process.env.GITEA_ACTIONS_ENABLED === "true";
const label = decodeDotenvQuotedValue(process.env.GITEA_ACTIONS_LABEL);
const foreignHost = decodeDotenvQuotedValue(process.env.GITEA_ACTIONS_FOREIGN_HOST);
const admin = {
  login: decodeDotenvQuotedValue(process.env.ADMIN_USERNAME),
  password: decodeDotenvQuotedValue(process.env.ADMIN_PASSWORD),
};

const ATTEMPTS = {
  "docker-socket": {
    command: `${CURL} --unix-socket /var/run/docker.sock http://docker/version`,
    refusal: /curl: \(7\) /,
  },
  metadata: {
    command: `${CURL} http://169.254.169.254/`,
    refusal: /returned error: 403/,
  },
  "metadata-past-the-proxy": {
    command: `${CURL} --noproxy '*' http://169.254.169.254/`,
    refusal: /curl: \((7|28)\) /,
  },
};
const FOREIGN_APP = {
  "foreign-app": {
    command: `${CURL} http://${foreignHost}/`,
    refusal: /returned error: 403/,
  },
};
const CONTROL = "gitea-itself";
const FOREIGN = "foreign";
const FORK_EVENTS = ["pull_request", "pull_request_target"];

function unique(name) {
  return `${name}-${Date.now().toString(36)}${randomBytes(3).toString("hex")}`;
}

/**
 * Args:
 *   on: what starts the workflow, an event name or a mapping with its filters.
 *   commands: the shell command of each job by job name.
 *   name: the name other workflows follow it by; without one it has none.
 *
 * Returns:
 *   The workflow file; JSON is valid YAML.
 */
function workflow(on, commands, name) {
  const jobs = Object.entries(commands).map(([job, run]) => [job, { "runs-on": label, steps: [{ name: "Probe", run }] }]);
  return JSON.stringify({ name, on, jobs: Object.fromEntries(jobs) });
}

/**
 * Args:
 *   request: the request fixture.
 *   base: Gitea's base URL without a trailing slash.
 *   account: the account whose login and password sign the calls.
 *
 * Returns:
 *   A function (method, path, status, data) that calls the API, expects the status and returns the response.
 */
function client(request, base, account) {
  return async (method, path, status, data) => {
    const response = await api(request, base, account, method, path, data);
    expect(response.status(), `${method} ${path} as ${account.login}`).toBe(status);
    return response;
  };
}

/**
 * Args:
 *   call: the client() of the account that commits.
 *   repository: owner and name.
 *   title: the commit message, by which the run list names the run.
 *   content: the workflow file.
 *   branch: a new branch for the commit; without one it goes to the default branch.
 *
 * Returns:
 *   The commit id.
 */
async function commitWorkflow(call, repository, title, content, branch) {
  const response = await call("POST", `/repos/${repository}/contents/.gitea/workflows/${unique("probe")}.yml`, 201, {
    content: Buffer.from(content).toString("base64"),
    message: title,
    new_branch: branch,
  });
  return (await response.json()).commit.sha;
}

async function runsOf(call, repository, event) {
  const { workflow_runs: runs } = await (await call("GET", `/repos/${repository}/actions/runs`, 200)).json();
  return runs.filter((run) => run.event === event);
}

async function runOf(call, repository, sha, event) {
  return (await runsOf(call, repository, event)).find((run) => run.head_sha === sha);
}

async function finishedRun(call, repository, sha, event) {
  let run;
  await expect
    .poll(
      async () => {
        run = await runOf(call, repository, sha, event);
        return run?.status;
      },
      { timeout: resolveTimeout(RUN_MS), message: `the ${event} run of ${repository} must finish` },
    )
    .toBe("completed");
  return run;
}

async function jobsOf(call, repository, run) {
  return (await (await call("GET", `/repos/${repository}/actions/runs/${run.id}/jobs`, 200)).json()).jobs;
}

async function createRepository(call) {
  const name = unique("actions");
  await call("POST", "/user/repos", 201, { name, auto_init: true, private: false });
  return `${admin.login}/${name}`;
}

async function openRun(page, base, repository, title) {
  await gotoOnion(page, `${base}/${repository}/actions`);
  await page.locator(".item-title").getByRole("link", { name: title, exact: true }).click();
}

/**
 * Args:
 *   call: the client() of an account that may create repositories.
 *   attempts: by job name the shell command and the refusal its log must show.
 */
async function expectRefused(call, attempts) {
  const repository = await createRepository(call);
  try {
    const commands = Object.fromEntries(Object.entries(attempts).map(([name, { command }]) => [name, command]));
    const sha = await commitWorkflow(
      call,
      repository,
      unique("reach"),
      workflow("push", { [CONTROL]: `${CURL} "$GITHUB_SERVER_URL/api/v1/version"`, ...commands }),
    );
    const jobs = await jobsOf(call, repository, await finishedRun(call, repository, sha, "push"));
    expect(Object.fromEntries(jobs.map((job) => [job.name, job.conclusion]))).toEqual({
      [CONTROL]: "success",
      ...Object.fromEntries(Object.keys(attempts).map((name) => [name, "failure"])),
    });
    for (const job of jobs.filter(({ name }) => name in attempts)) {
      const log = await (await call("GET", `/repos/${repository}/actions/jobs/${job.id}/logs`, 200)).text();
      expect(log, `${job.name} must fail because it is refused`).toMatch(attempts[job.name].refusal);
    }
  } finally {
    await call("DELETE", `/repos/${repository}`, 204).catch((error) => console.warn(`deleting ${repository} failed: ${error}`));
  }
}

exports.register = function (shared) {
  test.describe("gitea actions", () => {
    test.skip(!enabled, "GITEA_ACTIONS_ENABLED=false");

    const base = () => shared.env.gitEaBaseUrl.replace(/\/$/, "");

    test("administrator: a pushed workflow runs green and shows its log in Gitea", async ({ page, request }) => {
      test.setTimeout(resolveTimeout(RUN_MS + 120_000));
      const call = client(request, base(), admin);
      const repository = await createRepository(call);
      try {
        const title = unique("green");
        const sha = await commitWorkflow(
          call,
          repository,
          title,
          workflow("push", { build: 'git clone "$GITHUB_SERVER_URL/$GITHUB_REPOSITORY" work && test -s work/README.md && echo "proof-$((6 * 7))"' }),
        );
        expect((await finishedRun(call, repository, sha, "push")).conclusion).toBe("success");

        await shared.signIn(page, admin.login, admin.password);
        await openRun(page, base(), repository, title);
        await page.locator(".action-view-left").getByRole("link", { name: "build" }).click();
        await page.locator(".job-step-summary", { hasText: "Probe" }).click();
        await expect(page.locator(".job-log-line", { hasText: "proof-42" })).toBeVisible({ timeout: resolveTimeout(60_000) });
        await inAppLogout(page);
      } finally {
        await call("DELETE", `/repos/${repository}`, 204).catch((error) => console.warn(`deleting ${repository} failed: ${error}`));
      }
    });

    test("administrator: a job reaches Gitea but no Docker socket and no metadata address", async ({ request }) => {
      test.setTimeout(resolveTimeout(RUN_MS + 60_000));
      await expectRefused(client(request, base(), admin), ATTEMPTS);
    });

    test("administrator: a job reaches Gitea but no other app beside it", async ({ request }) => {
      test.skip(!foreignHost, "GITEA_ACTIONS_FOREIGN_HOST is empty: no other service shares a network with Gitea");
      test.setTimeout(resolveTimeout(RUN_MS + 60_000));
      await expectRefused(client(request, base(), admin), FOREIGN_APP);
    });

    test("administrator: every pull request from a foreign fork starts nothing until it is allowed", async ({ page, request }) => {
      test.setTimeout(resolveTimeout(3 * RUN_MS + 120_000));
      const call = client(request, base(), admin);
      const stranger = { login: unique("stranger"), password: `${randomBytes(18).toString("base64url")}Aa1!` };
      const asStranger = client(request, base(), stranger);
      const repository = await createRepository(call);
      const fork = `${stranger.login}/${repository.split("/")[1]}`;
      try {
        await commitWorkflow(call, repository, unique("target"), workflow("pull_request_target", { target: "true" }));
        await commitWorkflow(call, repository, unique("follower"), workflow({ workflow_run: { workflows: [FOREIGN] } }, { follower: "true" }));
        await call("POST", "/admin/users", 201, {
          username: stranger.login,
          email: `${stranger.login}@example.invalid`,
          password: stranger.password,
          must_change_password: false,
        });
        await asStranger("POST", `/repos/${repository}/forks`, 202, {});
        const propose = async () => {
          const title = unique("foreign");
          const branch = unique("branch");
          const sha = await commitWorkflow(asStranger, fork, title, workflow("pull_request", { foreign: "true" }, FOREIGN), branch);
          const opened = await asStranger("POST", `/repos/${repository}/pulls`, 201, { title, base: "main", head: `${stranger.login}:${branch}` });
          return { sha, number: (await opened.json()).number };
        };
        const expectHeld = async ({ sha }) => {
          for (const event of FORK_EVENTS) {
            await expect
              .poll(async () => (await runOf(call, repository, sha, event))?.status, { timeout: resolveTimeout(30_000), message: `the ${event} run must wait` })
              .toBe("waiting");
          }
          const own = await commitWorkflow(call, repository, unique("own"), workflow("push", { own: "true" }));
          expect(
            (await finishedRun(call, repository, own, "push")).conclusion,
            "the runner must be free and take a later job of the maintainer",
          ).toBe("success");
          for (const event of FORK_EVENTS) {
            const held = await runOf(call, repository, sha, event);
            expect(held.status, `the ${event} run must still wait`).toBe("waiting");
            expect((await jobsOf(call, repository, held)).map((job) => job.runner_id || null), `no runner may have taken the ${event} job`).toEqual([null]);
          }
        };

        const first = await propose();
        await expectHeld(first);
        expect(await runsOf(call, repository, "workflow_run"), "a held run must start no workflow that follows it").toEqual([]);
        await shared.signIn(page, admin.login, admin.password);
        await gotoOnion(page, (await runOf(call, repository, first.sha, "pull_request")).html_url);
        await page.locator(".action-view-header").getByRole("button", { name: "Approve", exact: true }).click();
        expect((await finishedRun(call, repository, first.sha, "pull_request")).conclusion, "once allowed the foreign run must run").toBe("success");
        await expect
          .poll(async () => (await runsOf(call, repository, "workflow_run")).length, { timeout: resolveTimeout(30_000), message: "once allowed the run must start the workflow that follows it" })
          .toBeGreaterThan(0);

        await call("POST", `/repos/${repository}/pulls/${first.number}/merge`, 200, { Do: "merge" });
        await expectHeld(await propose());
        await inAppLogout(page);
      } finally {
        await call("DELETE", `/admin/users/${stranger.login}?purge=true`, 204).catch((error) => console.warn(`deleting the stranger failed: ${error}`));
        await call("DELETE", `/repos/${repository}`, 204).catch((error) => console.warn(`deleting ${repository} failed: ${error}`));
      }
    });
  });
};
