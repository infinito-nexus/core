# 205 - Syncs Between Business Apps

## User Story

As an operator of Infinito.Nexus, I want the apps to exchange tickets, customers and events by themselves, so that nobody types the same thing twice and we keep as little code of our own as possible.

## Background

The operator decided on 2026-12-29 that Node-RED is the one place for every sync Infinito.Nexus ships ([203](203-web-app-nodered.md)), and that as much as possible is synced with as little own code as possible.
The first sync is [204](204-openproject-taiga-sync.md). This requirement adds the next three.
Five more steps were added on 2026-12-29. Each has a section of its own below, follows the same decisions and has its own switch.

## Confirmed Decisions

| # | Decision | Reason |
|---|---|---|
| 1 | Before anything is built, the first way that does the job is taken: a maintained add-on of one of the two apps, then a standard both speak (calendar, contacts or feed subscription), then a flow with maintained Node-RED nodes, and only then rules of our own. | Operator, 2026-12-29: as little own code as possible. |
| 2 | Each sync has its own switch, off by default. | Not every operator runs both apps for the same people. |
| 3 | Personal data goes only into the fields the other app needs. | Data protection. |

## Acceptance Criteria

### All three

- [x] The requirement page of each sync names which way of decision 1 was taken and why the earlier ones were not enough.
- [ ] The rules of [203](203-web-app-nodered.md) for state, retries, entries and mails hold.
- [ ] The accounts used see and change only what the sync needs, and none of them is an administrator where the app allows that.
- [ ] A change made by the sync starts no further change.
- [ ] An item deleted in one app is never deleted in the other.
- [ ] A dry run shows what would be joined, created or changed before a sync is switched on.

### Ticket to task: Zammad and OpenProject

- [ ] A ticket with a chosen tag or group creates one work package with title, link to the ticket and priority.
- [ ] The text of the ticket and the name of the customer are not copied, only the link.
- [ ] When the work package is closed, the ticket gets an internal note; the ticket itself stays open until a person closes it.

### Customers: ERPNext and EspoCRM

- [ ] A company and its contacts exist once in both apps with name, address, phone and mail, in both directions, and the newest change wins per field.
- [x] Two entries are joined only by a shared number or the VAT number, never by name alone; unclear pairs go into a list a person reads.
- [x] Bank data, prices and invoices stay in ERPNext.

### Events: Mobilizon and the Nextcloud calendar

- [ ] A public event of a chosen group appears in a chosen calendar, with changes and cancellations.
- [x] If the calendar subscription of the two apps does this alone, no flow is built.

### Alarms: the servers and Node-RED

- [ ] An alarm of a server goes by mail, Telegram or Matrix, and the settings choose the ways for each level.
- [ ] The direct way by mail stays and works when Node-RED does not answer.
- [ ] An alarm is never lost and never sent twice on the same way.
- [x] With the switch off, the alarms go the ways they went before.

### Photos and timer: Jellyfin and atmo

- [x] The profile photos of Jellyfin move only if Node-RED then needs neither access to containers nor the password of the directory administrator. Otherwise they stay, and this page says why.
- [ ] Node-RED can do the work of atmo's cron sidecar, with the interval, the time limit and the secret of today.
- [ ] The sidecar and Node-RED never let atmo take in events at the same time.
- [ ] A long time without a successful cycle sends one mail, a single failed cycle none.
- [x] With the switch off, the sidecar does the work as before.

### Ticket sales to the books: Pretix and ERPNext

- [ ] A paid order becomes a draft of an invoice with the tax and the number of the order.
- [x] Nothing is booked before a person agrees, and the account of the sync cannot book.
- [ ] A refund or a change becomes a note on the draft, or a draft of a credit note when the invoice is booked.
- [x] The same order never makes two drafts, also after a broken run or with a lost state.
- [x] No name, address or answer of a buyer leaves Pretix.

### Answers to a form: Nextcloud, Zammad and EspoCRM

- [ ] A new answer to a chosen form becomes a ticket in Zammad or a contact in EspoCRM, by a table of fields in the settings.
- [ ] The form names where the data goes. Without that sentence nothing goes over, and answers from before it stay in Nextcloud.
- [ ] A flood of answers is held back, and one mail a day says so.
- [ ] The same answer never makes two tickets or two contacts, also after a broken run or with a lost state.
- [ ] An answer changes no contact and no customer that exists already.

### Coming and going: Keycloak and OpenProject

- [x] A new account gives one list of tasks for the start, and a locked one a list for the hand-over, both from a template in the settings.
- [x] The lists hold the name of the account and nothing else about the person. The page of the runs, the mails and the log do not even hold that.
- [x] Only the group that takes care reads the lists, and the administrators of OpenProject. Nothing is written while anybody else could, and it is made up for later.
- [x] The accounts that are there when the sync begins get no list, and a flood of accounts is held back.
- [x] The same event never makes two lists, also after a broken run.
- [x] The accounts used change no account, no group and no right.

### Tests

- [x] Own rules have unit tests without Node-RED and without the apps.
- [ ] One end-to-end test per sync shows a person creating the item in one app and finding it in the other.

## Ways Taken

Decision 1 names four ways, and the first one that does the job is taken.
The search ran on 2026-12-29.

| Way | Tickets | Customers | Events |
|---|---|---|---|
| 1. A maintained add-on of one of the two | None. The only one found is a [prototype of the community](https://community.zammad.org/t/integrations-with-openproject/13623) that has not worked since Zammad 6.4. | None names both apps. Those for ERPNext connect other customer systems. | None needed. |
| 2. A standard both speak | None. A trigger of Zammad can call an address when a ticket gets a tag. That can create a work package, but it cannot show beforehand what would happen, cannot tell whether an earlier call succeeded, and never learns that the work ended. | None. Both can read and write contacts as files, which joins nothing and brings no later change. | **Taken.** Mobilizon offers a [calendar feed of every group](https://docs.mobilizon.org/5.%20Interoperability/4.flux_rss_ics/), and Nextcloud subscribes to it. |
| 3. A flow with maintained Node-RED nodes | The npm registry holds none for Zammad or OpenProject. | It holds none for ERPNext or EspoCRM. | Not needed. |
| 4. Rules of our own | **Taken.** [Zammad.md](../../roles/web-app-openproject/Zammad.md) | **Taken.** [ERPNext.md](../../roles/web-app-espocrm/ERPNext.md) | No flow is built. [Nextcloud.md](../../roles/web-app-mobilizon/Nextcloud.md) |

### Alarms

The mail keeps its sender of today, so nothing new is needed for it.
Telegram and Matrix share no standard with systemd, and maintained nodes exist for both: [node-red-contrib-telegrambot](https://www.npmjs.com/package/node-red-contrib-telegrambot) 19.0.5 (MIT, by windkh, November 2026) and [node-red-contrib-matrix-chat](https://www.npmjs.com/package/node-red-contrib-matrix-chat) 1.1.0 (by skylord123, October 2026).
They are not used. They are made for bots that also listen, the second one alone brings 18 further packages, and the state of the engine has to be written right before and right after a message so that none goes out twice.
Our own rules need one web request for each service: [sys-ctl-alm-router](../../roles/sys-ctl-alm-router/README.md).

### Photos and timer

The photos of Jellyfin stay where they are.
The task [photo_sync.yml](../../roles/web-app-jellyfin/tasks/utils/photo_sync.yml) needs both things Node-RED must not get:

- It reads the photos with the password of the directory administrator, or as root on the server itself. The directory has no other account for programs, and any further one could read all data of all people there.
- It opens the accounts for the native apps by commands inside the container of Jellyfin.

Only the last step, the upload of a photo, could move.
Everything else would stay, Node-RED would get the photos of all people, and it would need a key of Jellyfin that is good for everything.

For the timer of atmo, the four ways of decision 1 look like this:

1. Atmo brings a timer of its own, but it does not fire in the way the app runs here. That is why the sidecar exists.
2. The call is plain HTTP, but no standard makes one app call the other at fixed times.
3. A flow with the nodes of Node-RED can make the call. It would hold the secret readable in a header, and it would send either a mail for every failed cycle or none.
4. Rules of our own were taken: [atmo.rsvp](../../roles/web-app-atmo/README.md).

### Ticket sales to the books

1. The search found no add-on of Pretix or ERPNext that names the other one.
2. No standard both speak makes a draft of an invoice. Pretix can call an address when an [order changes](https://docs.pretix.eu/dev/api/webhooks.html), but it does not sign that call, and the call holds only the code of the order.
3. The npm registry holds no Node-RED node for Pretix.
4. Rules of our own were taken: [ERPNext.md](../../roles/web-app-pretix/ERPNext.md). They ask Pretix for the [orders that changed](https://docs.pretix.eu/dev/api/resources/orders.html) at a fixed interval.

### Answers to a form

1. The search found no add-on that makes a ticket or a contact out of a form. The app of Nextcloud for Zammad [shows tickets and their news](https://nextcloud.com/blog/introducing-the-zammad-integration-app-in-nextcloud-hub/) and opens none from a form.
2. Nextcloud can [call an address](https://docs.nextcloud.com/server/stable/admin_manual/webhook_listeners/index.html) when somebody answers a form. That call cannot fill a table of fields, cannot tell whether the answer is there already, and does not hold back a flood.
3. The npm registry holds no Node-RED node for the Forms app.
4. Rules of our own were taken: [Forms.md](../../roles/web-app-nextcloud/Forms.md). One set of rules serves both goals, and it reads the answers at a fixed interval, so that the limit for each day holds.

### Coming and going

1. Keycloak has [workflows](https://www.keycloak.org/2026/11/workflows-part-1-automating-identity-lifecycle) that act when an account is made or stays unused. Their steps in 26.8.4 send a mail and change the account itself; none reaches another application. OpenProject has no template that starts with a new account.
2. The standard for accounts is SCIM. The [server of OpenProject](https://www.openproject.org/docs/system-admin-guide/authentication/scim/) belongs to its paid edition, and it makes accounts, not tasks. Keycloak is [still building](https://www.keycloak.org/2026/02/scim-support-survey-feedback) the part that would call it.
3. The npm registry holds no Node-RED node for Keycloak.
4. Rules of our own were taken: [People.md](../../roles/web-app-openproject/People.md).

## Report

The customers ran on 2026-12-29 with ERPNext 16.64.1 and EspoCRM 10.1.9 as real programs and with the accounts the deploy creates.
The rules were called directly, without Node-RED, and their pairs were kept in memory:

- A company and its contact appear on the other side, in both directions, and changes follow.
- When both sides change the same field, the entry saved last wins. Both apps note that time for the whole entry and not for each field, so a later change of another field can decide.
- The same VAT number joins two companies. The same name does not, and the pair is listed.
- A renamed customer stays joined, and a deleted one deletes nothing.

The events ran on the same day with Nextcloud 34.0.7 as a real program and the task file of the role.
The feed came from a stand-in that writes it the way Mobilizon 5.3.0 does:

- An event is there after the first deploy. A new title, a new day, a new event and a cancellation follow.
- A second deploy changes nothing, and an account Nextcloud does not know stops the deploy and is named.

The calendar is a view of Mobilizon and keeps nothing of its own.
Therefore an event that is over or was deleted leaves it, and there are no entries of runs and no dry run.
What will show up can be read beforehand at the address of the feed.

The tickets ran with stand-ins for both apps only.
A run of every pair in a deployment is still open.

The alarms ran on the same day with Node-RED 5.0.12, PostgreSQL 16 and Synapse as real programs and with the program the servers call.
Telegram and the unit that sends the mail were stand-ins:

- An alarm arrives once in Matrix and once in Telegram. Eleven alarms at the same moment arrive once each, although Synapse refused some of them at first.
- When Telegram refuses a message, or Node-RED is stopped, killed while it sends, or gets a wrong signature, the mail goes out at once.
- A message Telegram refused is sent later. One whose arrival nobody can know is not repeated, and the mail stands in for it.
- When the mail fails, the ways the level does not name get the alarm.

The mail is sent by the server itself and not by Node-RED, because one sender for each way is what keeps an alarm from going out twice.
The part with systemd is still open.

The timer ran on the same day with Node-RED 5.0.12 and PostgreSQL 16 as real programs and a stand-in for atmo:

- The first cycle comes only after the time limit of a cycle, then one follows the other, and a slow one never meets the next.
- An outage sends one mail, the timer keeps trying, and it goes on by itself afterwards.
- The secret stands neither in the flows nor on the page of the runs nor in the output.
- Without the switch the flow is gone and no cycle comes any more.

The change from the sidecar to Node-RED and back on a server is still open.

The ticket sales ran on the same day with Pretix 2026.10.2, Node-RED 5.0.12, PostgreSQL 16 and ERPNext 16.64.1 as real programs and with the accounts the deploy creates:

- A paid order becomes one draft with its tax, however often the sync runs, and also after the engine was killed or lost its state.
- A change becomes a note on a draft. With a booked invoice it becomes a draft of a credit note over exactly what was taken away.
- ERPNext refuses the account of the sync when it tries to book, change or delete.
- A rate of tax without an account sends one mail, holds up no other order, and the order goes over once the settings name the account.

ERPNext ran on PostgreSQL there, where its own booking fails, so the test marked the invoices as booked in the database.
On the servers it runs on MariaDB. A booking by a person in the browser is still open.

The answers to a form ran on the same day with Node-RED 5.0.12, PostgreSQL 16 and EspoCRM 10.1.9 as real programs and with the account the deploy creates there.
The Forms app was a stand-in, and the account of Nextcloud was tried in Nextcloud 34.0.7 on its own:

- A form that is not shared is named on the page of the runs and in one mail.
- An answer from before the form was shared stays, the next one becomes a contact.
- A second answer with the same mail address stands in the stream of the contact, which stays as it is.
- Of a flood the allowed number goes over, and one mail names the rest.
- An answer whose pair was lost is found in EspoCRM again and written no second time.
- EspoCRM refuses the account of the sync when it tries to change or delete a contact.
- Neither the page of the runs nor the database of the engine holds what a person wrote.

A run with the real Forms app and a ticket in a real Zammad is still open.

The lists for coming and going ran on the same day with Keycloak 26.8.4, OpenProject 18.0.3, Node-RED 5.0.12 and PostgreSQL 16 as real programs, with the templates of the settings and with the client and the account the deploy creates:

- A new account has one list with its five tasks, a locked one a second list. The accounts from before have none.
- A person of the group reads the lists, another person of OpenProject does not find the project.
- Without the group, with a stranger in the project or with a public project nothing is written, the page of the runs says why, and the list follows once that is mended.
- The engine was killed in the middle of a list. The next run finished that list and made no second one.
- Of a flood the allowed number is made, and one mail names the rest.
- Neither the page of the runs nor the mails nor the output name an account.
- The client in Keycloak holds one right, to read accounts. A right somebody adds by hand is gone after the next deploy.

The browser test in a deployment is still open.

## Out of Scope

- Syncs with apps outside the server.
