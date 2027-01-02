# Adding a sync

This page is for a developer who wants two applications of the platform to stay in step through Node-RED.
The engine brings the timer, the retries, the state, the entries of the runs, the mail about a failure and the page that shows all of it.
A role brings only the rules: what to read, what follows from it, and how to write one change.

## Where the files lie

The rules of a sync belong to **one of its two applications**, never to `web-app-nodered`, which knows no other application by name.
Take the application whose records the sync mainly writes, or whose interface needs the most care, and say why in the README of that role.

| File of the owner | Content |
|---|---|
| `meta/services.yml` | The switch and the settings of the sync, below `services.nodered.syncs.<id>` |
| `files/javascript/sync/<id>/index.js` | The rules, and more modules beside it if they grow |
| `files/sql/sync/<id>/*.sql` | Optional. Statements for a database the rules use themselves. They lie below `sql/` beside the installed rules. |
| `tasks/sync/<id>.yml` | Collects addresses and credentials and hands the sync over |
| `tests/unit/javascript/files/sync/<id>/index.test.js` | Tests of the rules, without Node-RED |

The id holds lower-case letters, digits and single dashes, for example `left-right`.

## The rules

`index.js` exports one function. It receives the helpers of the engine and returns the rules:

| Function | Task |
|---|---|
| `check(settings)` | Throws a `PublicError` when a setting is missing or makes no sense. Called at the deploy, which then stops and shows the text, and at every start. |
| `verify(settings)` | Optional. Asks the applications whether the settings work, at the deploy and before anything is installed. When it throws, the deploy stops and shows the text, and the sync that runs stays as it is. The deploy tries again first when the error has `transient: true`. |
| `read(context)` | Reads both applications and the stored state, and returns a snapshot. When it fails, the whole sync pauses, longer each time and at most `stale_seconds`, whatever the application asks for. |
| `plan(snapshot, settings)` | Returns the list of actions. It reads and writes nothing, so a test needs no network. |
| `apply(action, context)` | Carries out one action. |
| `settle(results, context)` | Optional. Runs after the last action, for example to move a cursor. `results` maps each key to `done`, `error`, `waiting` (its next try is not due), `kept` (its last try failed) or `mailed` (its last try failed and a mail named it). |
| `release(context)` | Optional. Closes what `read` opened, however the run ends. |
| `notice({headers, body}, settings)` | Optional. Returns `true` when the notice sent to `/hooks/<id>` is signed by the application it claims to come from. Without this function every notice is refused. The proxy turns a notice away that is larger than `client_max_body_size` in `meta/server.yml`; the timer finds the change all the same. |
| `receive({headers, body}, context)`, `answer({headers, body}, context)` | Optional, both or none. For a sender that waits for the result: `receive` keeps what the notice brings in the state, a run follows, and what `answer` returns goes back as JSON. |

An action is a plain object:

| Field | Meaning |
|---|---|
| `key` | Names the item. Tries are counted per key. |
| `revision` | Changes when the item changes. A failed item is tried again only with another revision. Add the day when what stops an item is mended elsewhere, and it gets one more try each day. |
| `text` | One sentence for a person. It is shown on the page in a dry run, so it holds no content of a record. |
| `dry_run` | Optional. `true` shows the action and does not carry it out. |
| `waiting` | Optional, for rules that count their own tries: `{tries, error, nextTryAt}` shows the item with its last error and does not carry it out. |

An error of `apply` may say more: `transient: false` ends the tries at once, and `tries` replaces the number the mail names, for rules that count their own.

The `context` holds `settings`, `now()`, `log(line)` and `state`, the memory of the sync:

| Function of `state` | Task |
|---|---|
| `pairs(kind)` | All pairs of one kind of record, each as `{left, right, known}` |
| `savePair(kind, {left, right, known})` | Keeps a pair, with what both sides last agreed on in `known` |
| `dropPair(kind, left)` | Forgets a pair |
| `get(name)`, `set(name, value)` | One value under a name, such as a cursor; `null` when there is none |

The helpers of the engine:

| Helper | Task |
|---|---|
| `request(url, {method, headers, json, body, forward, secretPath, timeoutSeconds})` | One web request, which may take 30 seconds unless `timeoutSeconds` says otherwise. Every answer that is no success throws, and the engine decides about the next try. `refused` of the error is `true` when the request surely changed nothing. A redirect throws too; `forward: true` follows one, without the headers of the first request. Set `secretPath: true` when the path holds a credential, so that no error shows it. The text of a refusal stands in `answer` of the error alone, because it can hold personal data. |
| `download(url, {target, headers, trusted, timeoutSeconds})` | Loads a file to disk, whatever its size. The address may come from a stranger: a host that leads to an address inside the network is refused, also after a redirect, unless its origin stands in `trusted`. A redirect to another origin gets no headers. An address that can never be loaded throws a `RefusedError`, which is a helper too. |
| `upload(url, {source, method, headers, timeoutSeconds})` | Sends a file from disk, whatever its size. |
| `toJpeg(source, target, {quality})` | Turns a picture on disk into a JPEG, up to 4096 × 4096 pixels. |
| `connect({host, port, database, user, password})` | A connection to a PostgreSQL database other than the engine's own. Close it in `release`. |
| `sleep(seconds)` | Waits. |
| `delay(tries, headers, nowSeconds, {baseSeconds, capSeconds})` | The seconds until the next try, for rules that count their own: longer each time, never less than the server asks for. |
| `signed({algorithm, secret, body, signature})` | Compares the signature of a notice over the unchanged body. |
| `PublicError` | An error whose text a person may read. The text of every other error stays hidden, because it can hold personal data. |

## The smallest working example

The sync copies every new entry of `web-app-left` to `web-app-right` and belongs to `web-app-right`.

`roles/web-app-right/files/javascript/sync/left-right/index.js`:

```js
"use strict";

module.exports = ({ PublicError, request }) => ({
  check(settings) {
    if (!settings.left_url || !settings.right_url) {
      throw new PublicError("The addresses of both applications are needed");
    }
  },

  async read({ settings, state }) {
    const { json: entries } = await request(`${settings.left_url}/entries`);
    return { entries, copied: (await state.get("copied")) ?? [] };
  },

  plan: ({ entries, copied }) =>
    entries
      .filter((entry) => !copied.includes(entry.id))
      .map((entry) => ({ key: `entry ${entry.id}`, revision: String(entry.version), text: `Copy entry ${entry.id}`, entry })),

  async apply({ entry }, { settings, state }) {
    await request(`${settings.right_url}/entries/${entry.id}`, { method: "PUT", json: { title: entry.title } });
    await state.set("copied", [...((await state.get("copied")) ?? []), entry.id]);
  },
});
```

`roles/web-app-right/meta/services.yml`:

```yaml
nodered:
  bond: 1
  enabled: "{{ 'web-app-nodered' in group_names }}"
  shared: "{{ 'web-app-nodered' in group_names }}"
  syncs:
    left-right:
      enabled: false
      partner: web-app-left
      interval_seconds: 300
      stale_seconds: 1800
      dry_run: true
```

`roles/web-app-right/tasks/sync/left-right.yml`:

```yaml
- name: "🔗 Collect what the sync left-right needs"
  ansible.builtin.set_fact:
    right_sync_directory: "{{ lookup('path_absolute', 'roles/web-app-right/files/javascript/sync/left-right') }}"
    right_sync_settings:
      left_url: "{{ lookup('tls', 'web-app-left', 'url.origin') }}"
      right_url: "{{ lookup('tls', 'web-app-right', 'url.origin') }}"
  no_log: "{{ MASK_CREDENTIALS_IN_LOGS | bool }}"

- name: "🔗 Hand the sync left-right to the engine"
  ansible.builtin.include_role:
    name: web-app-nodered
    tasks_from: sync/register.yml
  vars:
    application_id: web-app-nodered
    nodered_sync_id: left-right
    nodered_sync_directory: "{{ right_sync_directory }}"
    nodered_sync_settings: "{{ right_sync_settings }}"
```

The call names `application_id`, because the deployment enters every role with its own id as a parameter, and such a parameter also holds for every role that is called from there. Without that line `web-app-nodered` looks for its container in the settings of your role, and the deploy stops. The same goes for the call of the other application.
The settings are facts because `application_id` means `web-app-nodered` inside the included tasks.

The role runs these tasks after its application answers, for the syncs that are active:

```yaml
- name: "🔍 Ask the engine for the active syncs"
  ansible.builtin.include_role:
    name: web-app-nodered
    tasks_from: sync/active.yml
  vars:
    application_id: web-app-nodered
    nodered_sync_owner: web-app-right

- name: "🔗 Hand every active sync over"
  ansible.builtin.include_tasks: "{{ role_path }}/tasks/sync/{{ right_sync_id }}.yml"
  loop: "{{ nodered_sync_ids }}"
  loop_control:
    loop_var: right_sync_id
```

It names `web-app-nodered` and the other application below `run_after` of its primary service, so that both answer by then.

On a server with `.onion` names the engine reaches the owner and the `partner` of an active sync through the proxy of the host. When the rules call a third application, name it in the list `peers` of the sync, so that its name is found too.

## Who hears of a failure

A mail names every item whose last try failed, once. It goes to the operator, and also to the addresses in `recipients` of the settings, if the sync has some.

## When the sync follows an older program

A sync that replaces a program of the platform goes on with what that program knew. The owner stops the program, reads its state and passes it to `sync/register.yml` as `nodered_sync_memory`:

```yaml
nodered_sync_memory:
  pairs:
    - kind: entry
      left: "17"
      right: "4"
      known: { version: 3 }
  values:
    - name: cursor
      value: 17
```

The database takes all of it in one statement, before the flow of the sync is installed. A row it refuses stops the deploy, and nothing is kept.
The memory is taken over once. Later deploys may pass it again, and it changes nothing.

The other way round, a run may still be under way when its flow is gone. Before the owner starts a program that does the work of a sync, it includes `sync/rest.yml` with `nodered_sync_id` and with `nodered_sync_seconds`, the time one run can take. The deploy then goes on once the last run has ended.

## When a sync is active

A sync runs only while all of this holds:

- `services.nodered.enabled` of its owner is on,
- `services.nodered.syncs.<id>.enabled` is on,
- its owner and its `partner` are both deployed.

The next deploy of `web-app-nodered` removes the flow of a sync that is no longer active. Its state stays, so that it goes on where it stopped when it comes back.

## Rules every sync keeps

- **One right each:** The sync signs in to both applications with accounts of its own that may do only what the sync does.
- **No account of a person:** A program that sets up such an account takes one that exists already only when it can tell that the account is its own, for example because the token or the password of the sync opens it, or because it holds the role of the sync and no other one. Every other one stops the deploy before anything is written. The second sign is needed when a rotation replaces the token and the password at once.
- **No loop:** The sync recognises its own changes and does not send them back.
- **No duplicate after a crash:** A created record carries a mark or a predictable name, and `read` joins it again, because a run can end between the creation and the stored pair.
- **Nothing is deleted in silence:** When a record vanishes on one side, the rules say what happens on the other, and a test covers it.
