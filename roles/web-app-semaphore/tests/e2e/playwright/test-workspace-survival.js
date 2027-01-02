const crypto = require("node:crypto");
const { test, expect } = require("@playwright/test");
const { resolveTimeout } = require("./timeouts");
const {
  keycloakAdminAddUserToGroup,
  keycloakAdminCreateUser,
  keycloakAdminDeleteUser,
  realmUsername,
  requireDotenvValue,
} = require("./personas");
const { strictFlag } = require("./personas/utils/workspace");
const workspaces = require("./workspace-fixture");

const LABEL = "workspace-survival";
const MARKER_ENVIRONMENT = "playwright workspace survival";
const VERDICT = "SURVIVAL_VERDICT";
const TENANT_MOUNT = "tenant";
const SURVIVAL_KV_PATH = "survival/planted";
const SECRET_FIELD = "value";
const OWNER_GROUP = "Owner";
const OWNER_TAG = "survivor";
const MEMBERS_TEMPLATE = "members";
const { ROTATION_TEMPLATE } = workspaces;
const EXPORT_TEMPLATE_PREFIX = "export";
const WEEKLY_CRON = /^\d{1,2} \d{1,2} \* \* [0-6]$/;
const PRESIGNED_LINK = /^https:\/\/\S+$/;
const SURVIVAL_PROBE = ["set -eu", "printf 'PROBE survived %s\\n' \"$1\"", ""].join("\n");
const SIGN_IN_MS = 2 * 60_000;
const REQUEST_MS = 30_000;
const WORKSPACE_MS = 30 * 60_000;
const ROTATION_MS = 10 * 60_000;
const MEMBERS_MS = 5 * 60_000;
const EXPORT_MS = 10 * 60_000;
const RELEASE_MS = SIGN_IN_MS + WORKSPACE_MS + 10 * REQUEST_MS;
const PLANT_MS = SIGN_IN_MS + 2 * WORKSPACE_MS + ROTATION_MS + 30 * REQUEST_MS + RELEASE_MS;
const VERIFY_MS = 3 * SIGN_IN_MS + WORKSPACE_MS + ROTATION_MS + workspaces.PROBE_RUN_MS + MEMBERS_MS + EXPORT_MS + 40 * REQUEST_MS;

function digest(text) {
  return crypto.createHash("sha256").update(text).digest("hex");
}

function freshPassword() {
  return `${crypto.randomBytes(18).toString("base64url")}Aa1!`;
}

function firstLine(error) {
  return String(error && error.message).split("\n")[0];
}

function workspacesProjectName() {
  return requireDotenvValue(process.env.SEMAPHORE_WORKSPACES_PROJECT_NAME, "SEMAPHORE_WORKSPACES_PROJECT_NAME");
}

exports.register = function (shared) {
  async function markers(page, projectId) {
    return (await shared.api(page, "GET", `/project/${projectId}/environment`)).filter(
      (environment) => environment.name === MARKER_ENVIRONMENT,
    );
  }

  /**
   * Args:
   *   page: a page carrying the administrator session.
   *   projectId: the app-control project.
   *   marker: the marker environment to rewrite.
   *   recorded: the env the marker carries from now on.
   */
  async function rewriteMarker(page, projectId, marker, recorded) {
    await shared.api(page, "PUT", `/project/${projectId}/environment/${marker.id}`, {
      id: marker.id,
      project_id: projectId,
      name: MARKER_ENVIRONMENT,
      json: "{}",
      env: JSON.stringify(recorded),
      password: null,
      secrets: [],
    });
  }

  /**
   * Args:
   *   page: a page carrying the administrator session.
   *   owner: `id` and `username` of the planted Owner.
   */
  async function deleteOwner(page, owner) {
    if (owner.id === undefined) {
      return;
    }
    for (const account of (await shared.api(page, "GET", "/users")).filter((user) => user.username === owner.username)) {
      const response = await shared.apiResponse(page, "DELETE", `/users/${account.id}`);
      expect([204, 404], `${LABEL}: deleting the Semaphore user ${owner.username} answered ${response.status()}`).toContain(
        response.status(),
      );
    }
    const admin = workspaces.superAdmin();
    await keycloakAdminDeleteUser(
      page.request,
      workspaces.keycloakBase(),
      workspaces.keycloakRealm(),
      owner.id,
      admin.username,
      admin.password,
      admin.options,
    );
  }

  /**
   * Args:
   *   fixture: the result of `workspaces.openWorkspace`.
   *   planted: receives the `owner` as soon as Keycloak holds it.
   *   recordOwner: async function receiving that `owner` before anything else runs.
   */
  async function plantOwner(fixture, planted, recordOwner) {
    const admin = workspaces.superAdmin();
    const username = realmUsername(OWNER_TAG);
    planted.owner = {
      username,
      id: await keycloakAdminCreateUser(
        fixture.context.request,
        workspaces.keycloakBase(),
        workspaces.keycloakRealm(),
        { username, email: `${username}@example.invalid`, firstName: "Survival", lastName: OWNER_TAG, password: freshPassword() },
        admin.username,
        admin.password,
        admin.options,
      ),
    };
    await recordOwner(planted.owner);
    const joined = await keycloakAdminAddUserToGroup(
      fixture.context.request,
      workspaces.keycloakBase(),
      workspaces.keycloakRealm(),
      shared.env.userGroupPath,
      username,
      admin.username,
      admin.password,
      admin.options,
    );
    expect(joined, `${LABEL}: ${username} must join ${shared.env.userGroupPath} to sign in to Semaphore`).toBe(true);
    const organization = await workspaces.markedOrganization(fixture.context, fixture.workspace, LABEL);
    const groups = await workspaces.keycloakAdmin(
      fixture.context,
      "GET",
      `organizations/${organization}/groups?first=0&max=100`,
      undefined,
      [200],
      LABEL,
    );
    const owners = groups.find((group) => group.name === OWNER_GROUP);
    expect(Boolean(owners), `${LABEL}: apply must create the organization group ${OWNER_GROUP}`).toBe(true);
    await workspaces.keycloakAdmin(
      fixture.context,
      "POST",
      `organizations/${organization}/members`,
      JSON.stringify(planted.owner.id),
      [201],
      LABEL,
    );
    await workspaces.withoutAdminEvents(
      fixture.context,
      () =>
        workspaces.keycloakAdmin(
          fixture.context,
          "PUT",
          `organizations/${organization}/groups/${owners.id}/members/${planted.owner.id}`,
          undefined,
          [204],
          LABEL,
        ),
      LABEL,
    );
  }

  /**
   * Args:
   *   browser: the Playwright browser.
   *   recorded: the env a plant left in its marker.
   *   check: async check of the planted workspace before its teardown,
   *     receiving the fixture and the Owner; none for a teardown alone.
   *
   * Returns:
   *   `failures`, every error of the check and of the teardown in order,
   *   `checked`, how many of them the check caused, and
   *   `released`, true once the teardown removed the Owner, the workspace
   *   with its runner, its repository and the tenant secret.
   */
  async function release(browser, recorded, check) {
    const context = await browser.newContext({ ignoreHTTPSErrors: true });
    const fixture = {
      ...workspaces.workspaceFixture(),
      context,
      page: await context.newPage(),
      workspace: recorded.SURVIVAL_WORKSPACE,
      applying: recorded.SURVIVAL_PROJECT_ID !== undefined,
      repository: recorded.SURVIVAL_PROJECT_ID !== undefined,
      staged: [`ws-${recorded.SURVIVAL_WORKSPACE}/${SURVIVAL_KV_PATH}`],
    };
    const owner = { id: recorded.SURVIVAL_OWNER_ID, username: recorded.SURVIVAL_OWNER_USERNAME };
    const failures = [];
    try {
      await shared.signInAsAdministrator(fixture.page, LABEL);
      fixture.giteaToken = await workspaces.storeGiteaToken(shared, fixture, LABEL);
      if (check) {
        await check(fixture, owner);
      }
    } catch (error) {
      failures.push(error);
    }
    const checked = failures.length;
    try {
      await deleteOwner(fixture.page, owner);
    } catch (error) {
      failures.push(error);
    }
    try {
      await workspaces.closeWorkspace(shared, fixture, LABEL);
    } catch (error) {
      failures.push(error);
    }
    return { failures, checked, released: failures.length === checked };
  }

  /**
   * Args:
   *   browser: the Playwright browser.
   *   page: a page carrying the administrator session.
   *   projectId: the app-control project.
   */
  async function sweep(browser, page, projectId) {
    for (const marker of await markers(page, projectId)) {
      const recorded = JSON.parse(marker.env);
      if (recorded.SURVIVAL_OWNER_ID !== undefined || recorded.SURVIVAL_PLANTING !== undefined) {
        const { failures } = await release(browser, recorded);
        if (failures.length > 0) {
          throw new AggregateError(
            failures,
            `${LABEL}: the teardown of ws-${recorded.SURVIVAL_WORKSPACE}, which an earlier first deploy planted and no update deploy released, failed: ${failures.map(firstLine).join("; ")}`,
          );
        }
      }
      await shared.api(page, "DELETE", `/project/${projectId}/environment/${marker.id}`);
    }
  }

  /**
   * Args:
   *   browser: the Playwright browser.
   *   body: async function receiving an administrator page and the
   *     app-control project; its context closes after it.
   *
   * Returns:
   *   What the body returned.
   */
  async function withAppControl(browser, body) {
    const context = await browser.newContext({ ignoreHTTPSErrors: true });
    try {
      const page = await context.newPage();
      await shared.signInAsAdministrator(page, LABEL);
      return await body(page, await workspaces.namedProject(shared, page, shared.env.projectName));
    } finally {
      await context.close();
    }
  }

  /**
   * Args:
   *   browser: the Playwright browser.
   */
  async function plant(browser) {
    const fixture = workspaces.workspaceFixture();
    const secret = crypto.randomBytes(16).toString("hex");
    const planting = { SURVIVAL_WORKSPACE: fixture.workspace, SURVIVAL_PLANTING: "true", SURVIVAL_SECRET_DIGEST: digest(secret) };
    const { project, marker } = await withAppControl(browser, async (page, appControl) => {
      await sweep(browser, page, appControl.id);
      await shared.api(page, "POST", `/project/${appControl.id}/environment`, {
        project_id: appControl.id,
        name: MARKER_ENVIRONMENT,
        json: "{}",
        env: JSON.stringify(planting),
        password: null,
        secrets: [],
      });
      return { project: appControl, marker: (await markers(page, appControl.id)).find((candidate) => JSON.parse(candidate.env).SURVIVAL_WORKSPACE === fixture.workspace) };
    });
    const planted = {};
    try {
      await workspaces.openWorkspace(shared, browser, fixture, "", LABEL);
      await rewriteMarker(fixture.page, project.id, marker, { ...planting, SURVIVAL_PROJECT_ID: String(fixture.result.project_id) });
      const path = `${fixture.result.alias}/${SURVIVAL_KV_PATH}`;
      fixture.staged.push(path);
      const token = await workspaces.storeVaultToken(fixture.context);
      await workspaces.vaultWrite(fixture.context, token, TENANT_MOUNT, path, { [SECRET_FIELD]: secret });
      await plantOwner(fixture, planted, (owner) =>
        rewriteMarker(fixture.page, project.id, marker, {
          ...planting,
          SURVIVAL_PROJECT_ID: String(fixture.result.project_id),
          SURVIVAL_OWNER_ID: owner.id,
          SURVIVAL_OWNER_USERNAME: owner.username,
        }),
      );
      await rewriteMarker(fixture.page, project.id, marker, {
        SURVIVAL_WORKSPACE: fixture.workspace,
        SURVIVAL_PROJECT_ID: String(fixture.result.project_id),
        SURVIVAL_OWNER_ID: planted.owner.id,
        SURVIVAL_OWNER_USERNAME: planted.owner.username,
        SURVIVAL_SECRET_DIGEST: digest(secret),
      });
    } catch (error) {
      let cleaned = true;
      if (planted.owner) {
        await deleteOwner(fixture.page, planted.owner).catch((cleanup) => {
          cleaned = false;
          console.warn(`${LABEL}: deleting ${planted.owner.username} after the failed plant failed: ${cleanup.message}`);
        });
      }
      await workspaces.closeWorkspace(shared, fixture, LABEL).catch((cleanup) => {
        cleaned = false;
        console.warn(`${LABEL}: the cleanup after the failed plant failed: ${cleanup.message}`);
      });
      if (cleaned) {
        await withAppControl(browser, (page) => shared.api(page, "DELETE", `/project/${project.id}/environment/${marker.id}`)).catch((cleanup) =>
          console.warn(`${LABEL}: removing the marker after the failed plant failed: ${cleanup.message}`),
        );
      }
      throw error;
    }
    await fixture.context.close();
  }

  /**
   * Args:
   *   browser: the Playwright browser.
   *   fixture: the planted workspace, `result` and `giteaToken` filled.
   *   owner: `id` and `username` of the planted Owner.
   *   recorded: the marker the first deploy left.
   */
  async function expectSurvived(browser, fixture, owner, recorded) {
    const { page, context } = fixture;
    const alias = fixture.result.alias;
    const tag = requireDotenvValue(process.env.SEMAPHORE_EXPORT_RUNNER_TAG, "SEMAPHORE_EXPORT_RUNNER_TAG");
    const carrying = (await shared.api(page, "GET", "/runners")).filter((runner) => (runner.tags || []).includes(tag));
    expect(
      carrying.map((runner) => [runner.tags, Boolean(runner.active)]),
      `${LABEL}: after the update exactly one active runner must carry the tag ${tag} and no other tag`,
    ).toEqual([[[tag], true]]);
    const operations = await workspaces.namedProject(shared, page, workspacesProjectName());
    const rotation = await workspaces.namedTemplate(shared, page, operations.id, ROTATION_TEMPLATE);
    expect(
      (await shared.api(page, "GET", `/project/${operations.id}/schedules`))
        .filter((schedule) => schedule.template_id === rotation.id)
        .map((schedule) => [Boolean(schedule.active), WEEKLY_CRON.test(schedule.cron_format)]),
      `${LABEL}: after the update ${ROTATION_TEMPLATE} must run on exactly one active weekly schedule`,
    ).toEqual([[true, true]]);

    const nonce = crypto.randomBytes(8).toString("hex");
    const probeWhat = `${LABEL}: the probe of ${alias} after the update`;
    const probe = await workspaces.runProbe(shared, fixture, fixture.result.project_id, SURVIVAL_PROBE, [nonce], probeWhat);
    workspaces.expectSucceeded(probe, probeWhat);
    expect(workspaces.probeLines(probe, "survived"), `${probeWhat}: the runner of ${alias} must run the probe`).toEqual([nonce]);

    const members = await workspaces.namedTemplate(shared, page, operations.id, MEMBERS_TEMPLATE);
    const syncWhat = `${LABEL}: members sync of ${alias} after the update`;
    workspaces.expectSucceeded(
      await workspaces.runTemplate(
        shared,
        page,
        operations.id,
        members.id,
        { WORKSPACE: fixture.workspace, MEMBERS_ACTION: "sync", WORKSPACE_SUSPENDED: "false" },
        MEMBERS_MS,
        syncWhat,
      ),
      syncWhat,
    );

    owner.password = freshPassword();
    await workspaces.keycloakAdmin(
      context,
      "PUT",
      `users/${owner.id}/reset-password`,
      { type: "password", value: owner.password, temporary: false },
      [204],
      LABEL,
    );
    const ownerContext = await browser.newContext({ ignoreHTTPSErrors: true });
    try {
      const ownerPage = await ownerContext.newPage();
      await shared.beforeEach({ page: ownerPage });
      await shared.signInViaOidc(ownerPage, owner.username, owner.password, `${LABEL} ${owner.username}`);
      expect(
        (await shared.api(ownerPage, "GET", "/projects")).map((project) => project.id),
        `${LABEL}: ${owner.username} must see ${alias} through the OIDC login after the update`,
      ).toContain(fixture.result.project_id);
      await shared.logout(ownerPage, `${LABEL} ${owner.username}`);
    } finally {
      await ownerContext.close();
    }

    owner.age = workspaces.ageIdentity();
    await workspaces.registerRecipient(browser, owner, LABEL);
    const exportProject = await workspaces.namedProject(
      shared,
      page,
      requireDotenvValue(process.env.SEMAPHORE_EXPORT_PROJECT_NAME, "SEMAPHORE_EXPORT_PROJECT_NAME"),
    );
    const template = await workspaces.namedTemplate(shared, page, exportProject.id, `${EXPORT_TEMPLATE_PREFIX} ${alias}`);
    const exportWhat = `${LABEL}: the export of ${alias} for ${owner.username} after the update`;
    const run = await workspaces.runTemplate(
      shared,
      page,
      exportProject.id,
      template.id,
      { WORKSPACE: fixture.workspace, EXPORT_FOR: owner.id },
      EXPORT_MS,
      exportWhat,
    );
    workspaces.expectSucceeded(run, exportWhat);
    const link = workspaces.lastLine(run.lines);
    expect(PRESIGNED_LINK.test(link), `${exportWhat}: the last output line must be the presigned link`).toBe(true);
    const download = await workspaces.http(context, "GET", link);
    await workspaces.expectStatus(download, [200], `${exportWhat}: the presigned link`);
    const archive = workspaces.readTar(await download.body());
    const member = (name) => (archive.find((candidate) => candidate.name === name) || {}).data;
    const passphrase = workspaces.ageDecrypt(member("passphrase.age"), owner.age.privateKey).toString("utf8");
    expect(
      workspaces
        .readKdbx(member("secrets.kdbx"), passphrase)
        .filter((entry) => entry.Title === `${SURVIVAL_KV_PATH}#${SECRET_FIELD}`)
        .map((entry) => digest(entry.Password)),
      `${exportWhat}: the archive must carry the tenant secret written before the update`,
    ).toEqual([recorded.SURVIVAL_SECRET_DIGEST]);
  }

  /**
   * Args:
   *   browser: the Playwright browser.
   */
  async function verify(browser) {
    await withAppControl(browser, async (page, project) => {
      const found = await markers(page, project.id);
      expect(found, `${LABEL}: the first deploy must have left exactly one marker environment "${MARKER_ENVIRONMENT}"`).toHaveLength(1);
      const recorded = JSON.parse(found[0].env);
      const alias = `ws-${recorded.SURVIVAL_WORKSPACE}`;
      if (recorded.SURVIVAL_PLANTING !== undefined) {
        const { failures } = await release(browser, recorded);
        if (failures.length === 0) {
          await shared.api(page, "DELETE", `/project/${project.id}/environment/${found[0].id}`);
        }
        throw new AggregateError(
          failures,
          `${LABEL}: the first deploy did not finish planting ws-${recorded.SURVIVAL_WORKSPACE}, so there is nothing to check; its teardown ${failures.length === 0 ? "succeeded" : `failed: ${failures.map(firstLine).join("; ")}`}`,
        );
      }
      const earlier = recorded[VERDICT];
      const earlierFailure = () => new Error(`${LABEL}: an earlier run of this update deploy checked ${alias} and failed: ${earlier}`);
      if (earlier !== undefined && recorded.SURVIVAL_OWNER_ID === undefined) {
        if (earlier !== "") {
          throw earlierFailure();
        }
        return;
      }
      const record = (verdict) => rewriteMarker(page, project.id, found[0], { ...recorded, [VERDICT]: verdict });
      if (earlier === undefined) {
        await record(`the check of ${alias} did not finish: the test timed out or its runner stopped`);
      }
      const check = async (fixture, owner) => {
        try {
          const workspaceProject = await workspaces.namedProject(shared, fixture.page, alias);
          expect(String(workspaceProject.id), `${LABEL}: the update must keep the project ${alias} in place`).toBe(
            recorded.SURVIVAL_PROJECT_ID,
          );
          fixture.result = { project_id: workspaceProject.id, alias };
          await expectSurvived(browser, fixture, owner, recorded);
        } catch (error) {
          await record(firstLine(error)).catch((cause) => console.warn(`${LABEL}: recording the cause for ${alias} failed: ${cause.message}`));
          throw error;
        }
        await record("");
      };
      const { failures, checked, released } = await release(browser, recorded, earlier === undefined ? check : undefined);
      const verdict = earlier !== undefined ? earlier : checked > 0 ? firstLine(failures[0]) : "";
      try {
        await rewriteMarker(
          page,
          project.id,
          found[0],
          released ? { SURVIVAL_WORKSPACE: recorded.SURVIVAL_WORKSPACE, [VERDICT]: verdict } : { ...recorded, [VERDICT]: verdict },
        );
      } catch (error) {
        failures.push(error);
      }
      if (earlier) {
        failures.unshift(earlierFailure());
      }
      if (failures.length > 1) {
        console.warn(`${LABEL}: ${alias} also failed: ${failures.slice(1).map(firstLine).join("; ")}`);
      }
      if (failures.length > 0) {
        throw failures[0];
      }
    });
  }

  test.describe("workspace survival", () => {
    test.describe.configure({ retries: 0 });

    test("workspace survival: a workspace planted before the update deploy still works after it", async ({ browser }) => {
      workspaces.requireWorkspaces();
      workspaces.skipWithoutPlatformHost();
      const updatePass = strictFlag(process.env.DEPLOY_IS_UPDATE, "DEPLOY_IS_UPDATE");
      test.setTimeout(resolveTimeout(updatePass ? VERIFY_MS : PLANT_MS));
      await (updatePass ? verify(browser) : plant(browser));
    });
  });
};
