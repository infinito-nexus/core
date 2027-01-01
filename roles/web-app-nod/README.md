# Nod

## Description

[Nod](https://github.com/n8n-io/nod) is a personal agent by the makers of n8n. You give it an errand in a chat, and it works on it with a browser and a workspace of its own. It can remember things, keep files, and build workflows in n8n. It is an app of its own, no n8n node and no part of n8n.

## Overview

This role runs the self-hosted stack of the pinned upstream release (`ref` in [`meta/services.yml`](./meta/services.yml)) for exactly one person. Upstream publishes no server image, so the deploy builds all images from the pinned commit.

Read this before you use it:

- Upstream calls Nod a research preview. It can make mistakes, and it acts on your behalf.
- Upstream asks for 2 cores, 8 GB of memory and 50 GB of disk. The first deploy builds three images, so it takes much longer than a later one.
- Nod belongs to one person. The gate opens it, saved logins included, to that person only. Who administers the server can still read the data on it, because the inventory holds the keys.
- The first click on the welcome page accepts the [Nod Terms of Use](https://n8n.io/legal/nod-terms-of-use/) of n8n GmbH. The owner should read them first.

| Container | Task | Reaches |
|---|---|---|
| `nod` | Web page, API and agent | Database, model gateway, n8n, internet |
| `nod-runtime` | Upstream's small proxy, the only holder of the Docker socket | Nothing |
| `nod-browser-main` | Chromium of the agent | Internet only |
| `nod-workspace-main` | Shell, files and tools of the agent | Internet only |
| `nod-browser-network`, `nod-workspace-network` | Firewall in front of the browser and the workspace | Internet only |

### The one person

`services.nod.owner` names the person by the key of the inventory's `users`. The default is `platform_administrator`.

```yaml
applications:
  web-app-nod:
    services:
      nod:
        owner: alice
```

The gate of the platform asks everybody to sign in. The proxy then compares the signed-in user name with the owner and answers 403 to everyone else, administrators included. For the owner it adds the access token of Nod to the request, and it replaces any `Authorization` header the browser sent. So nobody types the token, and it never reaches a browser. Without `web-app-keycloak` the deploy stops, because the proxy would hand the token to every visitor.

A change of the owner hands the whole Nod to the new person, with all conversations and saved logins. Remove the volumes and the database first when that is not what you want.

### Walls

- The server starts commands in the browser and the workspace through `nod-runtime`. That proxy knows only these two containers by name. It cannot start, stop or read any other.
- The browser and the workspace share the network of a firewall container each. The firewall drops every private, local and reserved address, all of IPv6, every public address the host holds, and `networks.internet.ip4`. A host behind a router does not hold its public address, so name it there. Both resolve names at the public resolvers, so names of the platform's containers mean nothing there. A firewall that cannot load its rules stops the container behind it.
- Upstream puts a firewall in front of the workspace only. This role puts the same script in front of the browser as well.
- All containers run without capabilities and without a way to gain new rights. Only the two firewall containers hold `NET_ADMIN`.

### Language model

When LiteLLM is usable, Nod talks to the shared gateway with a key of its own. The model must support tool calls and at least 64,000 tokens of context. Nod asks the same model whether an action is safe, so a weak model makes that check weak too. Nod reads the list of models only while it starts, so its start waits up to five minutes for the gateway, and the deploy lets Nod read the list again when the start got none. Without LiteLLM the page opens and asks for a model, which the owner sets under **Settings → Models**.

### Connection to n8n

Nod uses the instance-level MCP server of n8n. The platform's own MCP workflow in n8n offers no tool that builds workflows, so Nod cannot use that one.

With `web-app-n8n` on the same host and the platform administrator as the owner, the deploy lets n8n issue a token for that account and stores it in Nod. Nod acts in n8n with the rights of that account. A token that n8n issued to it earlier stops working at that moment.

Later deploys leave a stored connection alone. When n8n refuses the token one day, for example after a restore of n8n, remove n8n in Nod under **Apps** and deploy again.

For any other owner the deploy cannot sign in to n8n in their name. The owner does it once:

1. In n8n, open **Settings → Instance-level MCP**, choose the access token and copy it. The account needs access to n8n first.
2. In Nod, open **Apps → n8n**, enter `http://n8n:5678` as the address, paste the token and connect.

The consent page of n8n does not work here, because n8n stands behind its own gate. Use the token.

### What leaves the server

Usage data, feedback, conversation traces and the sign-up mail to n8n GmbH are switched off for the whole server. Connections through n8n's service, such as Gmail or Slack, point at a closed local port, because upstream offers no switch. Telegram and WhatsApp are off. The role has no setting that turns any of these on.

These still leave the server when the owner or the agent uses them:

| Receiver | What for |
|---|---|
| Provider of the chosen model | Conversation, files and pages the agent reads, unless the model runs locally |
| Exa, or OpenAI with a ChatGPT plan as the model | Built-in web search |
| Apps the owner connects directly, such as Notion or Linear | What the agent reads and does there |
| The voice service the owner chooses | Voice messages and spoken replies |
| Hugging Face | Download of a local voice model, when the owner chooses one |
| Websites the agent opens, and their icons | Browsing, downloads and saved logins |
| OpenStreetMap, Google Flights | Map cards and flight search |
| Name servers of Cloudflare and Google (`NETWORK_PUBLIC_DNS_RESOLVERS`) | Every name the browser and the workspace look up |

Nod asks Exa without an account. The privacy notice names the standard contractual clauses for this transfer, and they only hold once the operator has concluded Exa's [data processing addendum](https://exa.ai/dpa).

The page itself loads nothing from a foreign host. A map card therefore stays without its interactive map.

### Backup and restore

A complete backup needs four things: the database, the volumes `nod_data`, `nod_workspace_data`, `nod_workspace_tools` and `nod_browser_data`, and the `vault_key` and `access_token` of the inventory. The platform backs up the database and the volumes and stops the stack for it. To restore, deploy with the same inventory, restore the database and the volumes, and start the stack again.

The `vault_key` must never change. Nod encrypts every saved login with it and cannot read one without it.

### Deployment modes

Nod runs in Compose mode only. Its server finds the browser and the workspace by their container names on one Docker host, and both live in the network of another container. Swarm renames containers, spreads them over hosts and offers no shared container network.

Nod has no onion address, because it accepts one public address and that must be HTTPS.

## Features

- **Agent with hands:** Its own browser, shell, files and memory, on your server.
- **Platform login:** One named person enters without a second password; everybody else is refused.
- **Workflows in n8n:** Nod builds and runs workflows in the n8n of the platform.
- **Shared model gateway:** A key of its own at the platform's gateway.
- **No usage data:** Nothing goes to the makers of Nod.

## Further Resources

- [Upstream repository](https://github.com/n8n-io/nod)
- [Self-hosting guide](https://github.com/n8n-io/nod/blob/e108577988f55d35132d21b7143f62a67258e578/docs/src/content/docs/deploy/self-host.mdx)
- [Privacy notes](https://github.com/n8n-io/nod/blob/e108577988f55d35132d21b7143f62a67258e578/docs/src/content/docs/trust/privacy.md)
- [Licence: Apache-2.0](https://github.com/n8n-io/nod/blob/e108577988f55d35132d21b7143f62a67258e578/LICENSE), with speech parts under [GPL-3.0-or-later](https://github.com/n8n-io/nod/blob/e108577988f55d35132d21b7143f62a67258e578/NOTICE). The images are built on your server; whoever passes them on must follow both.
- The limits and health checks of the containers come from upstream's [compose.yaml](https://github.com/n8n-io/nod/blob/e108577988f55d35132d21b7143f62a67258e578/deployment/self-host/compose.yaml), Copyright 2026 n8n GmbH, Apache-2.0.

## Persona contract opt-outs

The shared `administrator` and `biber` journeys are blocked in [`templates/playwright.env.j2`](./templates/playwright.env.j2): only the owner of the round gets in, and Nod shows no logout control. [`test-owner.js`](./tests/e2e/playwright/test-owner.js) signs in both personas in every round instead, proves that the owner enters and the other one is refused, and ends the session through the platform logout.
