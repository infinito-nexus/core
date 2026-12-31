# 184 - Nod, a Personal Agent by n8n

## User Story

As a person with my own Infinito.Nexus server, I want [Nod](https://github.com/n8n-io/nod) as a role `web-app-nod` so that an agent of my own does errands for me with its own browser, builds workflows in my n8n, and keeps my files, its memory and my saved logins on my server.

## Background

Nod is a personal agent by the makers of n8n. It is no n8n node and no part of n8n. It is its own app under the Apache-2.0 licence, with speech parts under GPL-3.0-or-later, and upstream calls it a research preview.

### Upstream facts established by research

Read on 24 December 2026 at tag `nod-v0.11.3`, commit `e108577988f55d35132d21b7143f62a67258e578`. The n8n rows were read at tag `n8n@3.7.6`, the version `web-app-n8n` pins.

| Topic | Finding | Source |
| --- | --- | --- |
| People | One server belongs to one person. One access token opens everything. There are no accounts. | [self-host.mdx](https://github.com/n8n-io/nod/blob/e108577988f55d35132d21b7143f62a67258e578/docs/src/content/docs/deploy/self-host.mdx) |
| Parts | Server, PostgreSQL 17, a workspace container behind a firewall container, a browser container, and a small proxy that alone holds the Docker socket. | [compose.yaml](https://github.com/n8n-io/nod/blob/e108577988f55d35132d21b7143f62a67258e578/deployment/self-host/compose.yaml) |
| Images | No server image in a registry. Upstream builds from source, or offers bundles that expire after 14 days. AMD64 and ARM64 work. | self-host.mdx |
| Size | Upstream says to start with 2 cores, 8 GB of memory and 50 GB of disk. | self-host.mdx |
| Sign-in | The API takes the token as a cookie or as `Authorization: Bearer`. A header, when present, wins over the cookie. `Host` and `Origin` must equal `NOD_PUBLIC_URL`, which must be HTTPS unless it is loopback. | [access.ts](https://github.com/n8n-io/nod/blob/e108577988f55d35132d21b7143f62a67258e578/src/server/access.ts) |
| Token cookie | `POST /api/access` answers with a cookie that holds the token itself. | access.ts |
| Docker access | The proxy reads a few fields of exactly two containers, found by their names, and starts commands in them. Nothing else. | [docker-proxy.mjs](https://github.com/n8n-io/nod/blob/e108577988f55d35132d21b7143f62a67258e578/deployment/self-host/docker-proxy.mjs) |
| Firewall | Upstream puts a firewall container in front of the workspace only. The browser container has a network of its own, but nothing there blocks private addresses. | compose.yaml |
| Model | Any server that speaks the OpenAI API, through `OPENAI_COMPATIBLE_BASE_URL`. The model must support tool calls and at least 64,000 tokens of context. | [local-models.mdx](https://github.com/n8n-io/nod/blob/e108577988f55d35132d21b7143f62a67258e578/docs/src/content/docs/connect/local-models.mdx) |
| n8n | Nod connects to the instance-level MCP server of n8n at `/mcp-server/http`, with n8n's consent page or with its MCP access token. An API key of n8n does not work. | [mcp-api-cli.md](https://github.com/n8n-io/nod/blob/e108577988f55d35132d21b7143f62a67258e578/docs/src/content/docs/connect/mcp-api-cli.md) |
| n8n's side | The instance-level MCP server is off by default. `N8N_MCP_MANAGED_BY_ENV` with `N8N_MCP_ACCESS_ENABLED` turns it on. Each token belongs to one n8n user and acts with the rights of that user. | [mcp module](https://github.com/n8n-io/n8n/tree/5ca90b3563e78ee9bfc0aefa6e22d1d324cf3be1/packages/cli/src/modules/mcp) |
| The other MCP path | `web-app-n8n` offers `/mcp/infinito-mcp` today. It is one workflow with the single tool `infinito_health`. It cannot build workflows, so Nod cannot use it. | [mcp.py](../../roles/web-app-n8n/files/python/provision/mcp.py) |
| Data to n8n | Usage data, bug reports, conversation traces and the sign-up mail go to n8n GmbH. Each has a switch for the operator. | [privacy.md](https://github.com/n8n-io/nod/blob/e108577988f55d35132d21b7143f62a67258e578/docs/src/content/docs/trust/privacy.md), [configuration.md](https://github.com/n8n-io/nod/blob/e108577988f55d35132d21b7143f62a67258e578/docs/src/content/docs/deploy/configuration.md) |
| Connection service | Gmail, Slack and others run through a service of n8n and Composio. `NOD_COMPOSIO_PROXY_URL` names it. There is no switch for off: an empty value means the default. The value may be an HTTPS origin or a loopback address, and Nod calls it only when a person uses such an app. | [metadata.ts](https://github.com/n8n-io/nod/blob/e108577988f55d35132d21b7143f62a67258e578/src/providers/composio/metadata.ts) |
| Web search | Built-in searches go to Exa by default, without a key. | privacy.md |

### In-repo analogues

- [`web-app-openclaw`](../../roles/web-app-openclaw/): a personal agent behind the sign-in gate, with the shared model gateway.
- [`web-app-worldmonitor`](../../roles/web-app-worldmonitor/): images built from a pinned source.
- [`web-app-n8n`](../../roles/web-app-n8n/): the other end of the n8n connection.
- [`svc-ai-agent-broker`](../../roles/svc-ai-agent-broker/): how the project hands the Docker socket to one container.

## Proposed Decisions

The owner ordered on 23 December 2026 that Nod gets integrated, first as a requirement, then as a role. Everything more exact than that is a proposal of an agent. The operator has confirmed none of the decisions below.

| # | Decision | Reason |
| --- | --- | --- |
| 1 | One Nod for one person. A setting names that person. Everybody else is refused, administrators too. | The token opens this person's mail, files and saved logins. |
| 2 | Sign-in through the project's gate. The proxy adds Nod's token to the request behind the gate and drops the one a browser sends. | The person never sees or types a token, and it never reaches the browser. |
| 3 | The images are built from the pinned commit. | Upstream publishes none. |
| 4 | The database is the shared PostgreSQL of the project. | Nod takes any `DATABASE_URL`. |
| 5 | Only Nod's own small proxy gets the Docker socket. | The server runs a language model. With the socket it would own the host. |
| 6 | Everything that sends data to n8n GmbH is off for the whole server. Connections through n8n's service are off too. The role has no setting that turns any of it on. | The user must not have to find four switches, and the fifth does not exist. |
| 7 | With `web-app-n8n` on the same server, the deploy connects Nod to it. | That is the point of having both. |
| 8 | Compose only at first. | Nod reaches two containers by name on one Docker host. |
| 9 | The role does not deploy without the gate. | Without it the proxy would hand the token to every visitor. |
| 10 | The browser gets a firewall container too, with upstream's own script. | A web page can steer the browser. Upstream limits it only inside the app. |

## Acceptance Criteria

### Role

- [ ] `web-app-nod` deploys in compose mode, and a second deploy without a change reports no change.
- [ ] All images are built from the pinned commit, and no part of the build is tied to one of AMD64 or ARM64.
- [ ] Swarm mode is declared as not supported, with the reason in the README.
- [ ] The README says in plain words what Nod is, that it is a research preview, that it can make mistakes, and how much memory it needs.

### Sign-in

- [ ] The named person signs in once at the project's gate and stands in Nod. Nod asks for no token.
- [ ] Every other account is refused, an administrator too.
- [ ] A request without a sign-in gets no access, also when it brings its own `Authorization` header or a forged user header.
- [ ] The token appears in no page, no cookie, no log and no command line.
- [ ] Live answers over WebSocket and event streams work through the proxy.
- [ ] After logout the next request leads to the sign-in.
- [ ] A deploy without the gate stops with a message.

### Isolation

- [ ] The host publishes only the web port and the gate's port of Nod, both on the bind address of the project's proxy.
- [ ] The server, the browser and the workspace have no Docker socket. Through the small proxy the server cannot start, stop or read any other container.
- [ ] From the workspace and from the browser, the database, the model gateway, the other apps, the host and the home network cannot be reached, by address or by name.
- [ ] Every container of Nod runs without extra rights. Only the two firewall containers may change network rules.
- [ ] The key that encrypts saved logins, the token and the database password come from the project's secrets and stay the same on every deploy.

### Model

- [ ] Nod uses the shared model gateway with a key of its own. The deploy sets it up.
- [ ] The README names what a model must be able to do, and that a weak model also makes the safety check weak.
- [ ] Without a usable model the page says so, and the deploy stays green.

### n8n

- [ ] With `web-app-n8n` on the same server and the platform administrator as the named person, Nod lists n8n as connected after the deploy, without a step by hand.
- [ ] For any other named person the README has a guide of two steps, because the deploy cannot sign in to n8n in their name.
- [ ] A test asks Nod for a small workflow and finds it afterwards in n8n as a draft.
- [ ] The access Nod gets to n8n belongs to the named person or to an account made for it, never to all of n8n's users.
- [ ] A named person whom n8n does not let in gets no connection from the deploy.
- [ ] Without `web-app-n8n` nothing of it is configured, and nothing fails.

### Privacy

- [ ] From the first start through a first conversation, no request leaves for n8n GmbH, PostHog or Composio. A recording of all outgoing names proves it.
- [ ] The browser of the person loads nothing from a foreign host.
- [ ] The README lists what still leaves the server and to whom: the chosen model, the search service, websites Nod opens, name servers.
- [ ] Telegram and WhatsApp are off, and no setting of the role turns them on.

### Keeping it

- [ ] Backup and restore bring back the conversations, files, memory and saved logins on a fresh server that holds the same secrets.
- [ ] Health checks tell a broken browser or workspace from a broken server.

## Out of Scope

- Several people on one server. Each would need a Nod of their own.
- Nod as a helper of Hermes or OpenClaw.
- The desktop app of Nod.
- An onion address. Nod accepts one public address, and it must be HTTPS.

## Validation Apps

`web-app-nod` alone, and `web-app-nod` together with `web-app-n8n`, `web-app-keycloak` and `svc-ai-litellm`.

```bash
make compose-deploy mode=initialize apps=web-app-nod variant=1 full_cycle=true
make compose-deploy mode=initialize apps=web-app-nod variant=0 full_cycle=true
```
