# Changelog

## [18.2.0] - 2027-01-02

A long database upgrade no longer stops a deploy, and a check names first what an inventory lacks.

⚠️ Breaking:

- Hermes, n8n: need a new secret each, the deploy stops without it
- Keycloak: deploy it with Hermes and Odoo, else their sign-in pauses
- Keycloak: own programs on the shared client must send its secret now
- Inventory: a setting that cannot be worked out stops the deploy early
- Legal pages: the deploy stops when an AI provider cannot be named
- Matomo: full statistics at once need the cookie window, or it stops
- Roles: *swarm.jobs* replaces *two_jobs*, *third_job* in *meta/tests.yml*

✨ Added:

- Inventory: *validate* names each broken setting and each missing secret
- Open WebUI: *restricted_sign_in: true* admits only its role groups
- WordPress: a network moves along when its first address changes
- Cookie window: asks about comfort settings, such as the last searches
- Cookie settings: reachable on sites outside the main domain as well
- Jitsi: *peer_to_peer: true* lets two people talk directly again
- MariaDB: *upgrade.switch_seconds* sets how long an upgrade may take
- Swarm: *heartbeat_seconds* sets how often a node has to report
- Deploy: the log names the free space before and after a clean-up
- Roles: *per_network: false* for a start page with one fixed address
- Agents: *infinito agents skills* counts what each skill costs in tokens
- Agents: a cloud session answers its permission prompts by itself

🔧 Changed:

- MariaDB: the deploy waits up to an hour for an upgrade, not two minutes
- MariaDB: a stop in the middle of an upgrade can take a whole hour
- MariaDB: an app's own database counts as ready only after its upgrade
- Keycloak: the shared client signs people in by code and secret only
- Hermes: signs people in through a client of its own
- Odoo: the server itself fetches the sign-in from Keycloak, with a secret
- n8n: takes an identity only together with a secret of the front proxy
- Jitsi: a call of two runs over your own server, like a larger one
- Moodle: its own sign-in form no longer remembers the user name
- Legal pages: name the storage and the AI providers the apps really have
- Legal pages: more apps show the legal links on their own pages
- Menu: shows the account only where the dashboard signs people in
- Swarm: a busy node has more time before its containers move elsewhere
- Roles: a failed fetch from an own repository is tried three times
- Images: a build asks the fastest Ubuntu package server first
- Licence: says what public schools may run and what their visitors may do
- Charter: moved to *CHARTER.md* in the main folder, its rules stay

🐛 Fixed:

- Jellyfin: gets the new directory password before its first sign-in
- Joomla: the first update script waits until the installation has ended
- Matomo: plugins work again after a move to a newer MariaDB
- Moodle: a site older than release 17 gets its missing administrator
- Nextcloud: drops the Tor proxy when it leaves the onion network
- PeerTube: takes a large upload while it arrives, not afterwards
- Branding: a path to an own logo may hold a template
- Menu: shows a change at once, browsers keep no old copy
- Cookie window: all buttons of an app stay within reach while it is open

📦 Version jumps (net since 18.1.0):

- *svc-ai-litellm*: LiteLLM v1.106.6 to v1.108.36
- *web-app-erpnext*: v16.64.0 to v16.64.1
- *web-app-n8n*: 3.7.4 to 3.7.6

⬆️ Upgrade notes:

- Inventory: run *infinito administration inventory provision* first
- Inventory: this adds the new secrets of Hermes and n8n
- Inventory: then run *infinito administration inventory validate*
- LiteLLM: make a backup before its first start, it changes its database
- MariaDB: let a long first start work, do not stop its container
- WordPress: make a backup before you change the address of a network
- Keycloak: update Keycloak, Hermes and Odoo in one deploy
- Privacy: each visitor sees the cookie window once more

👥 Contributors:

- [Kevin Veen-Birkenbach](https://veen.world): all changes of this release

## [18.1.0] - 2026-12-31

PeerTube takes a new file for a published video, logs of apps are in one place.

✨ Added:

- PeerTube: replace the file of a video, its address stays the same
- PeerTube: accounts for tools that upload films, with a storage limit
- PeerTube: run a fork, for example one with several audio tracks per video
- Servers: *svc-net-keepalived* moves one address to a healthy server (alpha)
- Sign-in: 19 roles write a line for each refused sign-in to the journal
- Logs: nine more apps send their logs to the journal
- Logs: each line of the front proxy names the app it belongs to

🔧 Changed:

- Certificates: a renewal reloads the proxy instead of restarting it
- Collabora: runs with fewer rights, on Compose without any extra ones
- Ollama, PeerTube: set no limits of their own for open files any more

🐛 Fixed:

- Swarm: the log collector starts, its image reaches the own registry
- Alerts: a visit to an address such as */panic* raises no alert

📦 Version jumps (net since 18.0.0):

- *web-app-semaphore*: OpenTofu 1.13.12 to 1.13.13
- *web-app-peertube*: the fork of the test variant is new at v9.0.1

⬆️ Upgrade notes:

- Privacy: logs now hold account names and addresses of refused sign-ins
- PeerTube: turn off file replacement with *video_file.update.enabled: false*
- Shared address: it moves the address only, copy the data yourself

👥 Contributors:

- [Kevin Veen-Birkenbach](https://veen.world): PeerTube, logs, shared address
- [Walle](https://github.com/kevinveenbirkenbach/walle): PeerTube file swap

## [18.0.0] - 2026-12-28

Most apps move to a newer version, a shared menu and legal pages are new, and the licence changes.

⚠️ Breaking:

- Licence: Business Source License 1.1, check that free use still fits you
- MinIO: the role is gone, move its files to SeaweedFS before the update
- Data: most apps convert their data, only a 17.0.0 backup leads back
- Stalwart: copy the webmail address books out before the last backup
- Decidim: uploads outside SeaweedFS are lost, copy them out first
- Flowise: copy the uploads out first, the old container holds them
- PostgreSQL 19: the shared database converts, also in a swarm
- PostgreSQL 19: on ext4 the deploy first wants *backup_confirmed: true*
- Wazuh: 5.0.0 starts empty, alerts and agents need an export first
- GitLab: open background migrations stop the deploy, let them finish
- OpenCloud: 7 to 9 in one step, the role has no step for old data
- Magento: now *pre-alpha*; a shop stays on 2.4.8, pin PHP to *8.4-fpm*
- WordPress: the deploy replaces the core, its own core updates are off
- Moodle, MediaWiki: plugins added by hand are gone, the role must ship them
- Semaphore: own projects need a runner, the role sets up none for them
- Clean-up: a daily job deletes old Mastodon media and Nextcloud trash
- Docker: the deploy stops all containers, again at each Docker upgrade
- Legal pages: *web-svc-legal* stops without the group *web-svc-menu*
- Legal pages: the deploy stops until each chosen AI provider is named
- Legal pages: put in your own name, *imprint.html* is now in *legal/*
- Matomo: a visit counts only after the visitor agreed
- Access: 12 more apps admit only people in one of their role groups
- Access: 28 apps withdraw admin rights that were given inside the app
- Access: GitLab and Pixelfed admins sign in by Keycloak once before
- Keycloak: with mail on, local accounts confirm their address to sign in
- Sign-in: with Keycloak, some 40 apps hide their own password form
- Sign-in: without Keycloak, 13 apps demand a second factor
- Jellyfin: with Keycloak, apps sign in by Quick Connect, not by password
- SSO: an old local account is linked only by a verified address or a name
- SSO: GitLab, Weblate, BigBlueButton, WordPress keep only existing links
- BookWyrm, Bluesky: every account of the domain may sign in
- YOURLS: needs the new credential *admin_password*, the deploy stops without
- YOURLS: programs sign in with the signature token, not with a password
- Bluesky: the first visit gives user name and name to servers outside
- Friendica: each deploy closes the registration
- Matomo: Keycloak is on; people outside its role groups lose all sites
- Nextcloud: shows only directory groups named *web-app-nextcloud-…*
- Snipe-IT: the deploy stops before the directory replaces profile fields
- ERPNext: each deploy sets the rounding, default *Banker's Rounding*
- Admin pages: a deploy writes managed values back, copy your own first
- Keycloak: a deploy resets session times and rules for one-time codes
- Keycloak: admin events are now recorded, and deleted after 365 days
- Deploy: disk, clock and port checks run only with *--validate true*
- Unbound: port 53 is no longer open on the host
- Swarm: local ports of apps and databases are not open on the nodes
- Storage: containers reach the shared storage only through their volumes
- Repair: own Compose stacks outside */opt/compose/* are left alone
- Proxy: an own proxy in front must send the host name as SNI, else 421
- Proxy: a path with a *..* segment or a backslash gets the answer 400
- LDAP: entries carry the user name, such as *uid=platformadmin*
- LDAP: the directory answers only after a sign-in, own programs too
- Keycloak: the deploy refuses an account whose owner is not certain
- Matrix: the deploy stops when registration and Keycloak are both on
- Matrix: Element shows no map until you set *map_style_url*
- FusionDirectory: user managers cannot change administrators any more
- Semaphore: jobs reach platform services only under their public name
- LibreTranslate: needs the role *svc-ai-libretranslate-engine* beside it
- MCP: 16 of 24 servers refuse an own client that uses the shared key
- Backup: the account *backup* can only read backups as root
- Navigator: the address starts with *navigator*, no longer with *slides*
- Storage: list every other computer that mounts the shared storage
- Inventory: two users and secrets are missing, run *provision* first
- Mail: the deploy stops until the new group *web-app-email* is added
- Keycloak: *totp_enabled: false* now also needs *totp_enforced: false*
- LiteLLM: a failing provider key stops the deploy, each test can cost money
- Scan: a critical weakness in any image fails the deploy at its end
- Deploy: the prefix *MODE_* is gone, and its switch *ASSERT* is now *VALIDATE*
- Settings: upload sizes and sign-in switches have new keys
- Tor: *egress.enabled* is now *egress.route*: *none*, *onion* or *all*
- Inventory: remove *upstream_dns* of Pi-hole
- Inventory: remove the group of the hard container repair
- Roles: *svc-stack* replaces *sys-stk-full*, *-backend*, *-front-proxy*

✨ Added:

- Legal pages: imprint, privacy, cookies, licences from your inventory (draft)
- Legal pages: a window names the cookies and asks before statistics
- Menu: *web-svc-menu* puts apps and legal links on every site (alpha)
- Semaphore: pause and resume 59 of 95 apps, visitors see a notice (alpha)
- Logs: Loki and Grafana make 7 days of all host logs searchable (alpha)
- Access: *web-svc-access-request* lets people ask for a role (alpha)
- Access: OpenLDAP role groups reach about 30 apps every 15 minutes
- Sign-in: switch SSO, LDAP, own form, registration where an app has them
- Keycloak: sign out on this device or all, some apps keep their session
- Keycloak: roles *user-manager*, *auditor*, *impersonator* (acts as others)
- Dashboard: folders, search, app health, a lock where access is missing
- Inventory: a password can be a reference to OpenBao
- Inventory: *validate* names what the legal pages lack before a deploy
- WireGuard: the tunnel can run over IPv6 with *underlay: ipv6*
- AI: speech to text, text to English speech, *svc-ai-speech* (alpha)
- Presenton: a first draft of a presentation as PPTX or PDF (alpha)
- RomM: play your own retro games in the browser, it ships none (alpha)
- Nextcloud: *notify_push* tells clients about changes at once
- OpenPost: write a post once for several social networks
- OpenPost: turns posts from Mastodon, Pixelfed, PeerTube into drafts
- Nod: a personal agent for one person, builds workflows in n8n (alpha)
- Restore: a guide and a check that says whether a backup is complete
- PostgreSQL: *move_major* moves an app's own database to the pinned major
- Workspace: a code editor in the browser, in an isolated container
- Workspace: in a swarm the editor runs only without single sign-on
- Map Animator, World Monitor: map apps, tiles come from others (alpha)
- Roles: *fork* takes an official role from a copy the inventory names

🔧 Changed:

- Versions: Matomo 6, OpenProject 18, PeerTube 9, Mattermost 12, Baserow 3
- PostgreSQL: an app's own database stays on the major that wrote its data
- Docker: the deploy upgrades it, *apt upgrade* skips it
- Backup: dumps are compressed, 17.0.0 cannot restore them
- Second disk: each app stops once per move, copies are compared first
- Docker clean-up: looks only at the disk that holds the Docker data
- Gitea: the first copy of a large repository may take up to one hour
- Deploy: each account writes its own log, only that account can read it
- Element: sends no error reports or usage data by itself any more
- LAM: finds people with an account of its own, *directorylookup*
- Licence: files that extend an app also carry the licence of that app

🐛 Fixed:

- ERPNext: an update of the image migrates the site
- ERPNext: the scheduler of a new site runs, an old site keeps its state
- Funkwhale: sign-in is fast, also by e-mail address, and icons appear
- Funkwhale: finds its server again after a restart of all containers
- Host: output of apps is read as text, never as a command
- SSH: a user with several keys can sign in
- Restore: a database volume without a backup now ends in an error
- Deploy: an image is fetched again after a short network fault
- Registry cache: it serves stored images while a registry is away
- Matomo: an unfinished first start is taken up again
- Jellyfin, Magento, EspoCRM: an update sets up the declared administrator
- Shopware: after an update the shop answers on its configured address
- Matrix: invitations from and to other servers work
- Networks: a changed packet size no longer stops the deploy of an app
- Taiga: the background worker starts, mails and webhooks go out again
- Inventory: renaming users keeps the comments in the file
- Nextcloud: call recordings no longer stall at a fixed cap of two CPUs
- PeerTube: the request limit counts every visitor on their own
- XWiki: the sign-in through LDAP works
- SSO: two tabs can sign in at once, for apps behind the login proxy

🔒 Security:

- SSO: protects the identity the login proxy hands to an app
- Sign-in: Keycloak slows down password guessing, the lock ends by itself
- Sign-in: Funkwhale, YOURLS, Penpot, Bluesky follow single sign-on closely
- SeaweedFS: protects the files that people store in eight apps
- Host: protects the files that hold server settings

📦 Version jumps (net since 17.0.0):

- *dsk-gnt-claude*: 2.1.314 to 2.1.358
- *dsk-gnt-codex*: 0.166.0 to 0.180.0
- *dsk-gnt-pi*: 1.4.0 to 1.11.0
- *pkgmgr*: v2.4.0 to v2.22.0
- *svc-ai-agent-broker*: socket-proxy 1.13.1 to 1.14.0
- *svc-ai-libretranslate-engine*: v1.9.6 to v1.11.0
- *svc-ai-litellm*: v1.77.7 to v1.106.6
- *svc-ai-lmstudio*: llmster 0.0.25-1 to 0.1.6-1
- *svc-ai-lmstudio*: Ubuntu 22.04 to 27.04
- *svc-ai-ltengine*: commit 9b748dd to v0.1.1
- *svc-ai-ltengine*: Rust 1.99.0 to 1.101.0
- *svc-ai-nllb-engine*: Python 3.13.15-slim to 3.13-slim
- *svc-ai-ollama*: 0.40.15 to 0.40.25
- *svc-ai-s1*: Python 3.12.14-slim to 3.12-slim
- *svc-ai-tika*: 4.0.0 to 4.3.0
- *svc-bkp-volume-2-local*: backup-docker-to-local 7.1.1 to 8.0.8
- *svc-bkp-volume-2-local*: Alpine 3.24 to 3.25 in its test
- *svc-cache-package*: 3.91.1 to 3.99.2
- *svc-db-elasticsearch*: 9.5.5 to 9.6.0
- *svc-db-mariadb*: 13.0 to 13.1
- *svc-db-memcached*: 1.6.45 to 1.6.47
- *svc-db-openldap*: Debian 13.7 to 13.8
- *svc-db-postgres*: 18 to 19
- *svc-db-qdrant*: v1.20.0 to v1.21.0
- *svc-db-redis*: 8.10.3 to 8.12.2
- *svc-net-tor*: Debian 13.7 to 13.8
- *svc-prx-openresty*: 1.31.8.1 to 1.31.9.1
- *svc-runner*: BuildKit v0.34.2 to v0.35.2
- *sys-lint*: hadolint v2.15.1 to v2.17.0, shfmt v3.14.1 to v3.15.0
- *sys-os*: Fedora 44 to 45
- *sys-os*: Arch latest to 20260322, CentOS stream10 to 10
- *test-e2e-playwright*: v1.65.0 to v1.66.1
- *test-e2e-playwright*: axe 4.14.0 to 4.14.1
- *web-app-baserow*: 2.4.1 to 3.0.2
- *web-app-bigbluebutton*: dockerize v0.16.0 to v0.17.1
- *web-app-bluesky*: view 1.137.0 to 1.139.1
- *web-app-bookwyrm*: v0.9.4 to v0.10.2
- *web-app-bridgy-fed*: commit e7c6f80 to 58195bc
- *web-app-checkmk*: 2.4.0p39 to 2.4.0p44
- *web-app-dashboard*: 2.2.2 to 2.3.0
- *web-app-discourse*: v2026.10.0 to v2026.12.0
- *web-app-discourse*: core commit 7759038 to 5c4749e
- *web-app-discourse*: activity-pub commit d89d1b0 to b1d767b
- *web-app-discourse*: akismet commit 21ff08f to da936ed
- *web-app-discourse*: prometheus main to commit 12424c2
- *web-app-discourse*: docker_manager commit 8b13689 to 4bbb1d9
- *web-app-docs*: Mermaid 12.1.0 to 13.0.0
- *web-app-docs*: Python 3.13 to 3.14
- *web-app-erpnext*: v16.54.0 to v16.64.1
- *web-app-espocrm*: 10.0.11 to 10.1.9
- *web-app-fider*: v0.39.0 to v0.42.0
- *web-app-flowise*: SQLite library 13.0.3 to 13.2.0
- *web-app-funkwhale*: 2.0.13 to 2.0.18
- *web-app-gitea*: 28.3.0 to 28.5.0, MCP server 1.13.0 to 1.14.0
- *web-app-gitlab*: v19.5.3 to v19.7.0
- *web-app-hermes*: v2026.9.24 to v1.1.0, its numbers start again
- *web-app-hugo*: builder v0.169.0 to v0.172.1
- *web-app-jenkins*: 2.580.2 to 2.580.3
- *web-app-jenkins*: Mattermost plugin latest to 3.1.3
- *web-app-joomla*: 6.2.0 to 6.2.2, plg_system_keycloak 1.0.0 to 1.4.0
- *web-app-keycloak*: 26.8.2 to 26.8.4
- *web-app-kix*: stable to 38.1.0
- *web-app-lam*: 9.7 to 9.8
- *web-app-magento*: 2.4.8 to 2.4.9, PHP 8.4 to 8.5
- *web-app-magento*: nginx 1.28 to 1.30, OpenSearch 3.9.0 to 3.10.1
- *web-app-matomo*: 5.14.2 to 6.0.0
- *web-app-matrix*: Synapse v1.164.2 to v1.167.1, Element v1.12.33 to v1.12.38
- *web-app-mattermost*: v11.11.1 to v12.2.1
- *web-app-mattermost*: Alertmanager plugin v0.4.0 to v0.6.1
- *web-app-mattermost*: GitLab plugin v1.13.1 to v2.1.0
- *web-app-mattermost*: Jira plugin v5.0.0 to v5.1.1, Debian 13.7 to 13.8
- *web-app-mediawiki*: 1.46 to 1.47.0
- *web-app-mediawiki*: AWS extension v0.14.0 to v0.15.0
- *web-app-meta*: v2.0.4 to 2.3.0
- *web-app-mobilizon*: 5.2.4 to 5.3.0
- *web-app-moodle*: 5.3.0 to 5.3.2, auth_oidc v5.3.0 to v5.3.2
- *web-app-moodle*: step version 4.5.15 to 4.5.17 for old data
- *web-app-n8n*: 3.1.0 to 3.7.6
- *web-app-nextcloud*: Janus v1.4.0 to v1.4.7, NATS 2.12.6 to 2.15.4
- *web-app-nextcloud*: recording v0.2.1 to v0.3.1, Python 3.14.3 to 3.15.2
- *web-app-nextcloud*: Alpine of Janus 3.23.3 to 3.25.1
- *web-app-nextcloud*: context_agent 2.11.0 to 2.13.0, signaling 2.1.1 to 2.2.1
- *web-app-openbao*: 2.7.2 to 2.7.4
- *web-app-opencloud*: 7.2.4 to 9.1.2
- *web-app-openproject*: 17 to 18
- *web-app-opentalk*: LiveKit v1.13.11 to v1.14.1, RabbitMQ 4.4.0 to 4.4.2
- *web-app-openwebui*: 0.11.0 to 0.11.1
- *web-app-peertube*: v8.3.2 to v9.0.1
- *web-app-penpot*: 2.18.6 to 2.20.0
- *web-app-pgadmin*: 9.19 to 9.20
- *web-app-phpldapadmin*: 2.3.11 to 2.3.12
- *web-app-phpmyadmin*: phpredis 6.3.0 to 6.4.0
- *web-app-pihole*: 2026.10.1 to 2026.12.0
- *web-app-pretix*: v2026.9.0 to v2026.10.2
- *web-app-prometheus*: v3.16.0 to v3.17.0, Alertmanager v0.34.2 to v0.35.1
- *web-app-prometheus*: cAdvisor v0.55.1 to 0.61.1
- *web-app-prometheus*: node-exporter v1.12.1 to v1.13.1
- *web-app-prometheus*: blackbox-exporter v0.29.1 to v0.30.0
- *web-app-semaphore*: v2.19.17 to v2.20.26
- *web-app-shopware*: OpenSearch 3.9.0 to 3.10.1
- *web-app-snipe-it*: v8.8.3 to v8.8.7
- *web-app-socialhome*: 2026.11.7 to 2026.12.13
- *web-app-stalwart*: PostgreSQL 18 to 19, webmail 1.7.5 to 1.7.7
- *web-app-stalwart*: v1.0.3 to v1.3.2, WebUI v2.0.5 to v2.3.1
- *web-app-stalwart*: ClamAV 1.5.4 to 1.5.5, migration step 1.0.4 to 1.2.0
- *web-app-suitecrm*: 8.10.2 to 8.10.4
- *web-app-suitecrm*: phpredis 6.3.0 to 6.4.0
- *web-app-taiga*: main to 6.9.0
- *web-app-wazuh*: 4.14.10 to 5.0.0
- *web-app-weblate*: 2026.9 to 2026.12
- *web-app-wordpress*: 7.1.4 to 7.2.0, mcp-adapter v0.7.1 to v0.7.4
- *web-app-wordpress*: s3-uploads 3.0.10 to 3.0.14
- *web-app-xwiki*: 18.9.0 to 18.10.1, OIDC 2.30.0 to 2.32.0
- *web-app-zammad*: Elasticsearch 9.5.6 to 9.6.0
- *web-svc-api*: Python 3.13 to 3.15
- *web-svc-collabora*: 26.04.6.1.1 to 26.04.6.2.1
- *web-svc-coturn*: 4.18.0 to 4.19.2
- *web-svc-libretranslate*: v1.9.6 moved to its engine role, now nginx 1.31.11
- *web-svc-logout*: v1.5.2 to v1.6.0
- *web-svc-seaweedfs*: 4.52 to 4.59
- *web-svc-xmpp*: 26.09 to 26.12
- nginx 1.31.8 to 1.31.11: *web-app-fediwall*, *web-app-littlejs*
- nginx 1.31.8 to 1.31.11: *web-app-nextcloud*, *web-app-taiga*
- nginx 1.31.8 to 1.31.11: *web-svc-coturn*
- Python 3.13.15 to 3.14.11: *svc-ai-agent-broker*, *svc-ai-mcp-adapter*
- Python 3.13.15 to 3.14.11: *svc-db-qdrant*, *web-app-baserow*
- Python 3.13.15 to 3.14.11: *web-app-checkmk*, *web-app-fider*, *web-app-gitea*
- Python 3.13.15 to 3.14.11: *web-app-gitlab*, *web-app-jellyfin*
- Python 3.13.15 to 3.14.11: *web-app-jenkins*, *web-app-listmonk*
- Python 3.13.15 to 3.14.11: *web-app-mattermost*, *web-app-nextcloud*
- Python 3.13.15 to 3.14.11: *web-app-pretix*, *web-app-prometheus*
- Python 3.13.15 to 3.14.11: *web-app-snipe-it*, *web-app-zammad*
- Python 3.13.15 to 3.14.11: *web-svc-libretranslate*, *web-svc-translate*
- Ansible: *ansible.mariadb* 6.0.2 to 6.0.3
- Ansible: *community.general* 14.0.0 to 14.1.0
- Ansible: *community.docker* 5.4.0 to 5.4.2, *hetzner.hcloud* 7.2.0 to 7.3.0
- Python: *ruff* 0.17.3 to 0.17.8

⬆️ Upgrade notes:

- Backup: make the last full backup with 17.0.0 and copy it to another host
- Files: copy out Decidim, Flowise and the webmail address books before it
- MinIO: move its files first, its guide deploys a version in between
- Inventory: run *inventory provision*, then *inventory validate*
- PostgreSQL 19: set *backup_confirmed: true* where the disk uses ext4
- Magento: a shop that stays on 2.4.8 pins PHP to *8.4-fpm*
- Deploy: update the whole host in one run, without *--id*
- Taiga: mails about old changes can arrive in one burst after the update

👥 Contributors:

- [Kevin Veen-Birkenbach](https://veen.world): updates, sign-in, menu, AI
- [Evangelos Tsakoudis](https://evangelostsak.com): OpenPost, WireGuard IPv6
- [Alejandro Roman Ibanez](https://github.com/AlejandroRomanIbanez): deploy time
- [Prageeth Panicker](https://github.com/pragepani): Pixelfed access log
- [Walle](https://github.com/kevinveenbirkenbach/walle): Hermes version pin

## [17.0.0] - 2026-11-08

Breaking:

- Credentials: apps sign in with their own platform administrator account
- Roles: prefix *desk-* is now *dsk-*, *web-app-mig* is now *web-app-meta*
- Roles: *web-svc-css* is now *web-svc-design*; *web-app-sphinx* is removed
- SeaweedFS: the S3 server is now *web-svc-seaweedfs*; the console stays

Added:

- i18n: gettext catalogs for 182 languages, machine-translated per PR
- Docs: *web-app-docs* serves every release as a translated site per language
- Dashboard: role descriptions and menus show in every translated language
- Dashboard: *services.dashboard.display: false* hides a role's tile
- Design: one corporate design is derived from a single base color
- Design: 79 apps carry the palette, title and logo through their own themes
- Networks: clearnet and onion come from one registry, one instance each
- Keycloak: one oauth2-proxy per network; */admin* only for declared networks
- Storage: seven apps keep uploads and attachments in SeaweedFS buckets
- API: *web-svc-api* serves a public REST API over role data and translations
- Translation: *web-svc-translate* is one gateway with memory and a glossary
- Translation: an NLLB model covers 136 languages
- AI: LiteLLM routes one alias to the model that can serve the request
- AI: *svc-ai-agent-broker* starts a personal agent per user and platform
- Open WebUI: retrieval, web search and code execution come from the platform
- Mattermost: Agents, Alertmanager, GitLab, Jenkins, Jira and Jitsi plugins
- PostgreSQL: an older cluster is upgraded in place with *pg_upgrade --link*
- Upgrades: Nextcloud, Moodle, OpenProject and Joomla step old data to the pin
- Stalwart: a 0.16 store is migrated to 1.0 during the deploy
- Stalwart: the platform administrator manages Stalwart through SSO
- Mail: a DMARC aggregate report address (rua) is published
- Playbooks: host-wide stop, start and report playbooks
- Update: the update checks host and inventory and pulls images ahead
- Update: an Arch host whose kernel lost its modules is rebooted safely
- Cleanup: stacks and nginx configs of roles no longer served are removed
- Licensing: every role declares the licence of the software it deploys
- Proxy: per-app nosniff, Referrer-Policy, Permissions-Policy and HSTS
- Health: an alert fires on end-of-life or unpatched PHP runtimes
- GPU: an NVIDIA GPU is handed through to nested containers
- Roles: custom roles are pulled from sources declared in the inventory
- Workstation: coding agents, Blender and Laya install against the gateway
- CI: the deploy matrix runs on amd64 and arm64

Changed:

- Wazuh: the SIEM console is reachable over Tor as well as on clearnet
- Lifecycle: Confluence, Jira, MinIO and phpLDAPadmin are end of life
- Lifecycle: Akaunting and Mailu are end of life; Stalwart stays the default
- Odoo: the image is back on 19.0, the line its storage modules support
- BigBlueButton: shared notes replace the Etherpad and bbb-pads containers
- Pretix: the image is built from the tagged source on Python 3.13
- LM Studio: the preview image is replaced by an own llmster build

Fixed:

- Keycloak: a self-service e-mail change can no longer take over an account
- Keycloak: a rotated admin password is absorbed instead of locking out
- Keycloak: an SSO login returns to the page that asked for it
- Passwords: admin passwords converge on every deploy, not only at install
- Passwords: database and admin secrets stay off process command lines
- Backup: restores keep extended attributes and the volume mountpoint
- Deploy: a hung image pull or build no longer stalls a deploy
- Deploy: self-built images rebuild when their build inputs change
- Swarm: services roll when a local image changes under the same tag
- Baserow, Pixelfed: containers are no longer recreated on every deploy
- Demo: demo data is seeded only with *MODE_DEMO*
- MediaWiki: the login session is shared across replicas
- Magento: catalog changes reach the storefront without a cron
- Matomo, Shopware, EspoCRM: data volumes follow an image upgrade
- Onion: Jenkins and Joomla logins return to the onion host they began on
- Mail: */root/.msmtprc* is written with mode 0600
- Update: a host stops before a restart when its kernel lost its modules
- Odoo: object storage works again

Version jumps (net since 16.2.3):

- *pkgmgr*: v2.0.4 to v2.4.0
- *svc-ai-lmstudio*: preview image to llmster 0.0.25-1 on Ubuntu 22.04
- *svc-ai-ollama*: 0.40.7 to 0.40.15
- *svc-db-qdrant*: v1.19.2 to v1.20.0
- *svc-db-redis*: 8.10.2 to 8.10.3
- *svc-opt-swapfile*: v1.0.0 to v1.0.1
- *svc-prx-openresty*: 1.31.1.1 to 1.31.8.1
- *svc-runner*: BuildKit v0.34.1 to v0.34.2
- *sys-ctl-hlth-csp*: csp-checker 3.1.0 to 3.2.0
- *test-e2e-playwright*: v1.64.1 to v1.65.0
- *web-app-bigbluebutton*: v3.0.23 to v3.0.39, webrtc-sfu v2.22.0 to v2.24.0
- *web-app-bigbluebutton*: FreeSWITCH v1.10.12 to v1.11.3
- *web-app-bigbluebutton*: dockerize v0.15.2 to v0.16.0
- *web-app-bluesky*: view 1.135.0 to 1.137.0
- *web-app-bookwyrm*: v0.9.3 to v0.9.4
- *web-app-checkmk*: 2.4.0p37 to 2.4.0p39
- *web-app-discourse*: v2026.9.0 to v2026.10.0, core main to commit 7759038
- *web-app-discourse*: activity-pub main to commit d89d1b0
- *web-app-discourse*: akismet main to commit 21ff08f
- *web-app-discourse*: ldap-auth master to commit 9776c1d
- *web-app-discourse*: docker_manager main to commit 8b13689
- *web-app-erpnext*: v16.52.0 to v16.54.0
- *web-app-espocrm*: 10.0.10 to 10.0.11
- *web-app-fider*: stable to v0.39.0
- *web-app-funkwhale*: 2.0.12 to 2.0.13
- *web-app-gitea*: 28.2.0 to 28.3.0, MCP server 1.10.0 to 1.13.0
- *web-app-gitlab*: v19.5.1 to v19.5.3
- *web-app-hugo*: builder v0.168.0 to v0.169.0
- *web-app-jenkins*: 2.580.1 to 2.580.2
- *web-app-joomla*: 6.1.4 to 6.2.0
- *web-app-keycloak*: 26.8.1 to 26.8.2, oauth2-proxy v7.15.5 to v7.15.6
- *web-app-matomo*: 5.14.0 to 5.14.2
- *web-app-matrix*: Synapse v1.163.0 to v1.164.2, Element v1.12.32 to v1.12.33
- *web-app-mattermost*: 12.0.0 to v11.11.1, own image on Debian 13.7
- *web-app-meta*: latest to v2.0.4
- *web-app-moodle*: auth_oidc v5.2.1 to v5.3.0
- *web-app-n8n*: 2.45.1 to 3.1.0
- *web-app-nextcloud*: Janus v1.4.0 on Alpine 3.23.3, context_agent 2.9.1 to 2.11.0
- *web-app-nextcloud*: Talk recording built on Python 3.14.3-alpine3.23
- *web-app-odoo*: 20.0 to 19.0
- *web-app-openbao*: 2.7.1 to 2.7.2, auth-ldap v0.1.0 to v0.2.0
- *web-app-opentalk*: LiveKit v1.13.10 to v1.13.11
- *web-app-peertube*: v8.3.1 to v8.3.2
- *web-app-penpot*: 2.18.3 to 2.18.6
- *web-app-pgadmin*: 9.18 to 9.19
- *web-app-pihole*: 2026.10.0 to 2026.10.1
- *web-app-pixelfed*: 20261021 to v0.15.2
- *web-app-pretix*: 2026.8.0 to v2026.9.0, own image on Python 3.13
- *web-app-prometheus*: v3.15.1 to v3.16.0, Alertmanager v0.34.1 to v0.34.2
- *web-app-prometheus*: blackbox-exporter v0.29.0 to v0.29.1
- *web-app-shopware*: 2.10 to 2.11, PHP 8.3 to 8.3.36
- *web-app-snipe-it*: v8.8.1 to v8.8.3
- *web-app-socialhome*: 2026.10.20 to 2026.11.7
- *web-app-stalwart*: v0.16.27 to v1.0.3, WebUI v1.0.11 to v2.0.5
- *web-app-wazuh*: 4.14.9 to 4.14.10, certs generator 0.0.4 to 0.0.5
- *web-app-wordpress*: 7.1.3 to 7.1.4
- *web-app-xwiki*: 18.8.0 to 18.9.0
- *web-app-xwiki*: OIDC 2.29.1 to 2.30.0, LDAP 9.16.6 to 9.16.7
- *web-app-zammad*: Elasticsearch 9.5.5 to 9.5.6
- *web-svc-collabora*: 26.04.5.1.1 to 26.04.6.1.1
- *web-svc-logout*: v1.4.2 to v1.5.2
- *web-svc-seaweedfs*: 4.48 to 4.52
- Ansible: *ansible.mysql* 5.2.0 replaced by *ansible.mariadb* 6.0.2
- Ansible: *community.general* 13.5.0 to 14.0.0, *ansible* pinned to 14.4.0
- nginx 1.31.7 to 1.31.8: *web-app-fediwall*, *web-app-littlejs*
- nginx 1.31.7 to 1.31.8: *web-app-nextcloud*, *web-app-taiga*, *web-svc-coturn*
- Python: *ruff* 0.17.1 to 0.17.3

Upgrade notes:

- Credentials: 30 roles keep their old admin account until it is reset
- Roles: rename *desk-*, *web-app-mig* and *web-svc-css* in the inventory
- Odoo: an instance already on 20.0 cannot be moved back to 19.0
- Stalwart: the first deploy migrates a 0.16 store to the 1.0 format
- Lifecycle: Confluence, Jira, MinIO and phpLDAPadmin no longer deploy
- n8n 3 and community.general 14 are major upgrades

Contributors:

- [Kevin Veen-Birkenbach](https://veen.world): i18n, design, networks, AI
- [Prageeth Panicker](https://github.com/pragepani): Wazuh over Tor, Pixelfed

## [16.2.3] - 2026-10-21

Added:

- PHP: 20 apps load a shared hardening ini against CVE-2026-109618/109619
- PHP: Moodle, Nextcloud and Shopware FPM workers restart every 200 requests
- Agents: *i8-release-article* drafts release articles, banners and posts

Changed:

- PHP: *expose_php* and *session.upload_progress* are off in all hardened apps
- PHP: *memory_limit* is unlimited for now; Joomla and Magento keep theirs
- Proxy: no openresty version and no *X-Powered-By*; HSTS lasts one year

Fixed:

- Install: an end-of-life distro Node.js is replaced by the current LTS
- Install: the upstream Node.js install stops on non-Linux hosts
- Moodle: ES module URLs ending in *.js* reach Moodle instead of a 404
- BigBlueButton: the welcome help link points at the documentation
- Tests: the Bluesky public API CSP origin is no longer probed as a page
- CI: swarm diagnostics collect package manager logs first, on every node

Version jumps (net since 16.2.2):

- *web-app-erpnext*: v16.51.2 to v16.52.0
- *web-app-gitlab*: v19.5.0 to v19.5.1
- *web-app-n8n*: 2.45.0 to 2.45.1
- *web-app-pixelfed*: 20261020 to 20261021
- *web-app-prometheus*: v3.15.0 to v3.15.1

Upgrade notes:

- PHP: the first deploy recreates every PHP container once for the new mount
- PHP: pull patched images (PHP 8.2.35, 8.3.36, 8.4.27, 8.5.12) and redeploy
- PHP: drop *memory_limit = -1* from *hardening.ini* after patched images
- Friendica: account imports are capped at 64 MiB while the limit is unlimited
- Akaunting (PHP 8.1) and FusionDirectory (PHP 7.4) stay unpatched; see TODOs

Contributors:

- [Kevin Veen-Birkenbach](https://veen.world): PHP hardening, Node.js, Moodle

## [16.2.2] - 2026-10-21

Fixed:

- Moodle: a fresh install with MCP enabled mints its token on Moodle 5.3
- Moodle: debug deployments keep the component cache; swarm pages load fast
- Playwright: a stuck image pull times out and retries instead of hanging

Version jumps (net since 16.2.1):

- *svc-ai-ollama*: 0.40.6 to 0.40.7
- *svc-runner*: BuildKit v0.34.0 to v0.34.1
- *web-app-erpnext*: v16.51.1 to v16.51.2
- *web-app-opentalk*: RabbitMQ 4.3.6 to 4.4.0
- *web-app-wazuh*: 4.14.6 to 4.14.9
- *web-app-xwiki*: AI LLM 0.10 to 0.11, OIDC authenticator 2.29.0 to 2.29.1

Upgrade notes:

- Device backup: the device needs a filesystem like ext4 or xfs, not FAT

Contributors:

- [Kevin Veen-Birkenbach](https://veen.world): Moodle, Playwright pull

## [16.2.1] - 2026-10-20

Fixed:

- Cache: the package cache frontend starts again; 16.2.0 broke its nginx
- Snipe-IT: SSO login works again on v8.8.1 behind oauth2-proxy
- Snipe-IT: the SSO header is only trusted with the proxy's shared secret
- Wazuh: seeded bcrypt salts no longer leak a fast password digest

Version jumps (net since 16.2.0):

- *web-app-socialhome*: 2026.10.17 to 2026.10.20

Upgrade notes:

- Snipe-IT: re-run *infinito administration inventory provision* once

Contributors:

- [Kevin Veen-Birkenbach](https://veen.world): cache, Snipe-IT SSO, bcrypt

## Older Releases

- [016.002.000-2026-10-20.md](docs/changelog/016.002.000-2026-10-20.md)
- [016.001.000-2026-10-19.md](docs/changelog/016.001.000-2026-10-19.md)
- [016.000.001-2026-10-18.md](docs/changelog/016.000.001-2026-10-18.md)
- [016.000.000-2026-10-18.md](docs/changelog/016.000.000-2026-10-18.md)
- [015.000.000-2026-10-03.md](docs/changelog/015.000.000-2026-10-03.md)
- [014.002.000-2026-09-22.md](docs/changelog/014.002.000-2026-09-22.md)
- [014.001.000-2026-09-21.md](docs/changelog/014.001.000-2026-09-21.md)
- [014.000.000-2026-09-19.md](docs/changelog/014.000.000-2026-09-19.md)
- [013.000.000-2026-08-26.md](docs/changelog/013.000.000-2026-08-26.md)
- [012.000.000-2026-08-08.md](docs/changelog/012.000.000-2026-08-08.md)
- [011.006.000-2026-07-08.md](docs/changelog/011.006.000-2026-07-08.md)
- [011.005.000-2026-07-04.md](docs/changelog/011.005.000-2026-07-04.md)
- [011.004.000-2026-07-01.md](docs/changelog/011.004.000-2026-07-01.md)
- [011.003.000-2026-06-29.md](docs/changelog/011.003.000-2026-06-29.md)
- [011.002.000-2026-06-28.md](docs/changelog/011.002.000-2026-06-28.md)
- [011.001.000-2026-06-27.md](docs/changelog/011.001.000-2026-06-27.md)
- [011.000.000-2026-06-27.md](docs/changelog/011.000.000-2026-06-27.md)
- [010.001.001-2026-06-24.md](docs/changelog/010.001.001-2026-06-24.md)
- [010.001.000-2026-06-23.md](docs/changelog/010.001.000-2026-06-23.md)
- [010.000.001-2026-06-19.md](docs/changelog/010.000.001-2026-06-19.md)
- [010.000.000-2026-06-19.md](docs/changelog/010.000.000-2026-06-19.md)
- [009.003.000-2026-06-11.md](docs/changelog/009.003.000-2026-06-11.md)
- [009.002.000-2026-06-03.md](docs/changelog/009.002.000-2026-06-03.md)
- [009.001.000-2026-06-01.md](docs/changelog/009.001.000-2026-06-01.md)
- [009.000.002-2026-05-29.md](docs/changelog/009.000.002-2026-05-29.md)
- [009.000.001-2026-05-28.md](docs/changelog/009.000.001-2026-05-28.md)
- [009.000.000-2026-05-28.md](docs/changelog/009.000.000-2026-05-28.md)
- [008.000.005-2026-05-28.md](docs/changelog/008.000.005-2026-05-28.md)
- [008.000.004-2026-05-28.md](docs/changelog/008.000.004-2026-05-28.md)
- [008.000.003-2026-05-28.md](docs/changelog/008.000.003-2026-05-28.md)
- [008.000.002-2026-05-28.md](docs/changelog/008.000.002-2026-05-28.md)
- [008.000.001-2026-05-28.md](docs/changelog/008.000.001-2026-05-28.md)
- [008.000.000-2026-05-27.md](docs/changelog/008.000.000-2026-05-27.md)
- [007.000.000-2026-05-08.md](docs/changelog/007.000.000-2026-05-08.md)
- [006.000.000-2026-04-25.md](docs/changelog/006.000.000-2026-04-25.md)
- [005.002.000-2026-03-21.md](docs/changelog/005.002.000-2026-03-21.md)
- [005.001.000-2026-02-28.md](docs/changelog/005.001.000-2026-02-28.md)
- [005.000.000-2026-02-25.md](docs/changelog/005.000.000-2026-02-25.md)
- [004.001.000-2026-02-17.md](docs/changelog/004.001.000-2026-02-17.md)
- [004.000.003-2026-02-16.md](docs/changelog/004.000.003-2026-02-16.md)
- [004.000.002-2026-02-15.md](docs/changelog/004.000.002-2026-02-15.md)
- [004.000.001-2026-02-15.md](docs/changelog/004.000.001-2026-02-15.md)
- [004.000.000-2026-02-13.md](docs/changelog/004.000.000-2026-02-13.md)
- [003.000.000-2026-02-11.md](docs/changelog/003.000.000-2026-02-11.md)
- [002.001.009-2026-02-10.md](docs/changelog/002.001.009-2026-02-10.md)
- [002.001.008-2026-02-09.md](docs/changelog/002.001.008-2026-02-09.md)
- [002.001.007-2026-02-09.md](docs/changelog/002.001.007-2026-02-09.md)
- [002.001.006-2026-02-09.md](docs/changelog/002.001.006-2026-02-09.md)
- [002.001.005-2026-02-09.md](docs/changelog/002.001.005-2026-02-09.md)
- [002.001.004-2026-02-08.md](docs/changelog/002.001.004-2026-02-08.md)
- [002.001.003-2026-02-08.md](docs/changelog/002.001.003-2026-02-08.md)
- [002.001.002-2026-02-08.md](docs/changelog/002.001.002-2026-02-08.md)
- [002.001.001-2026-02-08.md](docs/changelog/002.001.001-2026-02-08.md)
- [002.001.000-2026-02-08.md](docs/changelog/002.001.000-2026-02-08.md)
- [002.000.000-2026-02-08.md](docs/changelog/002.000.000-2026-02-08.md)
- [001.000.000-2026-02-03.md](docs/changelog/001.000.000-2026-02-03.md)
- [000.012.000-2026-01-25.md](docs/changelog/000.012.000-2026-01-25.md)
- [000.011.000-2026-01-10.md](docs/changelog/000.011.000-2026-01-10.md)
- [000.010.000-2026-01-08.md](docs/changelog/000.010.000-2026-01-08.md)
- [000.009.000-2026-01-07.md](docs/changelog/000.009.000-2026-01-07.md)
- [000.008.000-2026-01-06.md](docs/changelog/000.008.000-2026-01-06.md)
- [000.007.002-2026-01-06.md](docs/changelog/000.007.002-2026-01-06.md)
- [000.007.001-2026-01-06.md](docs/changelog/000.007.001-2026-01-06.md)
- [000.007.000-2026-01-05.md](docs/changelog/000.007.000-2026-01-05.md)
- [000.006.000-2025-12-31.md](docs/changelog/000.006.000-2025-12-31.md)
- [000.005.000-2025-12-30.md](docs/changelog/000.005.000-2025-12-30.md)
- [000.004.000-2025-12-29.md](docs/changelog/000.004.000-2025-12-29.md)
- [000.003.005-2025-12-21.md](docs/changelog/000.003.005-2025-12-21.md)
- [000.003.004-2025-12-21.md](docs/changelog/000.003.004-2025-12-21.md)
- [000.003.003-2025-12-21.md](docs/changelog/000.003.003-2025-12-21.md)
- [000.003.002-2025-12-19.md](docs/changelog/000.003.002-2025-12-19.md)
- [000.003.001-2025-12-18.md](docs/changelog/000.003.001-2025-12-18.md)
- [000.003.000-2025-12-17.md](docs/changelog/000.003.000-2025-12-17.md)
- [000.002.001-2025-12-10.md](docs/changelog/000.002.001-2025-12-10.md)
- [000.002.000-2025-12-10.md](docs/changelog/000.002.000-2025-12-10.md)
- [000.001.001-2025-12-10.md](docs/changelog/000.001.001-2025-12-10.md)
- [000.001.000-2025-12-09.md](docs/changelog/000.001.000-2025-12-09.md)
