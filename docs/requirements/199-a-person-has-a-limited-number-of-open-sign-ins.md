# 199 - A Person Has a Limited Number of Open Sign-Ins

## User Story

As a person with one account for all applications, I want my oldest sign-in to end when I sign in on more devices than my administrator allows, so that a forgotten browser does not stay signed in for me.

## Context (2026-12-25)

- Keycloak brings the step "User Session Count Limiter" (`user-session-limits`) for its sign-in flows. It either refuses the new sign-in or ends an old one.
- The [Keycloak guide](https://docs.redhat.com/en/documentation/red_hat_build_of_keycloak/26.4/html/server_administration_guide/configuring-authentication_server_administration_guide) says that every flow needs the step on its own, that the settings are not copied between flows, and that a sign-in through another provider counts only when a flow after it holds the step.
- The role [`web-app-keycloak`](../../roles/web-app-keycloak/README.md) keeps its other session settings under `services.keycloak.realm` in [`meta/services.yml`](../../roles/web-app-keycloak/meta/services.yml).

## Decisions

Decision 1: operator, card `1b9f8ff699b28492` of 2026-12-25.
Decisions 2 to 4: proposal of the implementing agent.

1. **Ten open sign-ins per person.** That is enough for phone, tablet, computers and apps. Not chosen: five, or no limit.
2. **The oldest sign-in ends, the new one works.** Not chosen: to refuse the new sign-in, because it locks out a person who no longer has the old device.
3. **One limit for the whole realm.** Not chosen: a second limit per application, because both together can end the sign-in of the wrong application (keycloak issue 38016).
4. **Accounts of machines are not counted.** A service that signs in with its own client has no session of a person.

## Acceptance Criteria

### Setting

- [ ] `services.keycloak.realm.sso_sessions_per_user` in `meta/services.yml` holds the limit, and its value is 10.
- [ ] An inventory can set another whole number from 1 on.
- [ ] The value 0 switches the limit off.
- [ ] Any other value stops the deployment with the name of the setting.

### Behaviour

- [ ] With a limit of N, the sign-in number N + 1 of a person succeeds.
- [ ] After it, exactly N sign-ins of this person are open, and the one that was idle for the longest time has ended.
- [ ] The ended browser has to sign in again at its next visit to an application.
- [ ] Sign-ins of other persons stay open.
- [ ] The limit holds for the sign-in in the browser.
- [ ] The limit holds for the sign-in with name and password without a browser (direct grant).
- [ ] The limit holds for the sign-in after a reset of the password.
- [ ] The limit holds for the sign-in through another provider, where one is set up.
- [ ] A person who signs in with a second factor keeps the level of that sign-in when it ends an older one (keycloak issue 54444).
- [ ] The administrator of the realm finds in the events which sign-in ended and when.
- [ ] Such an event is deleted after the same time as the events of the administrators in this realm.

### Existing Installations

- [ ] An update puts the limit into a realm that already exists, without a new import.
- [ ] A second deployment with the same value changes nothing.
- [ ] A changed value is in force after the next deployment.
- [ ] Changes that an administrator made in other steps of the flows stay.

### Tests

- [ ] Unit: the template of the realm holds the step with the configured limit in every flow of this document, and no step for the value 0.
- [ ] Integration: the task that updates an existing realm adds the step once, changes its value, and removes it for 0.
- [ ] E2E: with a limit of 2, a person signs in with three browsers; the first one has to sign in again, the second and the third stay signed in.
- [ ] E2E: the browser tests of all applications that sign in through Keycloak pass with the limit of 10.

## Open Points

- The browser tests sign in with few persons many times. Whether they stay below ten open sign-ins at once is measured before the limit is switched on.
- The names of the settings of the step are read from the Keycloak version the role runs, not from memory.

## Cross-linking

- Issue: opened with this document.
- Pull request: to be named by the implementing change.
