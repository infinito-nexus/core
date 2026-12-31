# 171 - Presenton Role behind the oauth2-proxy SSO Gate

People who have to present something need a first draft of their slides from a few sentences.
They must not give their text to a foreign service for that, because it is often internal.
[Presenton](https://github.com/presenton/presenton) writes such a draft with the model behind the platform's gateway and hands it over as PPTX or PDF.

## User Story

As a member of an organisation on Infinito.Nexus, I want to turn a few sentences into a first draft of a presentation with a model the platform runs itself so that my text stays on the platform.

## Background

### Upstream facts established by research

Verified on 2026-12-24 against the source and the image of release `v0.9.13-beta` (2026-12-16).

| Topic | Finding | Source |
|---|---|---|
| Licence | Apache-2.0 for the source. The image also carries the export engine `@presenton/export-core` 1.1.2 as a ready-made bundle whose package names no licence, so the role declares `mirror_policy: skip` and the project hands out no copy of the image. | [LICENSE](https://github.com/presenton/presenton/blob/v0.9.13-beta/LICENSE), [sync script](https://github.com/presenton/presenton/blob/v0.9.13-beta/scripts/sync-presentation-export.cjs) |
| Image | `ghcr.io/presenton/presenton`, one index for `linux/amd64` and `linux/arm64`. One container runs nginx on port 80, Next.js, FastAPI, an MCP server and Chromium for the export. | [Dockerfile](https://github.com/presenton/presenton/blob/v0.9.13-beta/Dockerfile) |
| Sign-in | Several local accounts with a password and exactly one administrator, who creates the others. No OIDC, no trusted proxy header. SSO is part of the paid Presenton Enterprise. | [auth/](https://github.com/presenton/presenton/tree/v0.9.13-beta/servers/fastapi/api/v1/auth), [README](https://github.com/presenton/presenton/blob/v0.9.13-beta/README.md) |
| Separation | Presentations, slides, chats, pictures and tasks carry an owner, and every query of a request is limited to it. | [database.py](https://github.com/presenton/presenton/blob/v0.9.13-beta/servers/fastapi/services/database.py) |
| No sign-in mode | `DISABLE_AUTH=true` drops accounts and owners and makes every visitor an administrator. | [middlewares.py](https://github.com/presenton/presenton/blob/v0.9.13-beta/servers/fastapi/api/middlewares.py) |
| Model | A LiteLLM provider with `LITELLM_BASE_URL`, `LITELLM_API_KEY` and `LITELLM_MODEL`. After the first start the values in the database win over the environment. | [provider_settings.py](https://github.com/presenton/presenton/blob/v0.9.13-beta/servers/fastapi/services/provider_settings.py) |
| Without a model | The administrator is led to the model settings. Everybody else reads "Instance not configured" and "Ask the administrator to configure the AI providers in Settings." | [ConfigurationInitializer.tsx](https://github.com/presenton/presenton/blob/v0.9.13-beta/servers/nextjs/app/ConfigurationInitializer.tsx) |
| Pictures | `DISABLE_IMAGE_GENERATION=true` switches them off. Icons come from the image itself. | [get_env.py](https://github.com/presenton/presenton/blob/v0.9.13-beta/servers/fastapi/utils/get_env.py) |
| Foreign hosts | Mixpanel in the browser unless `DISABLE_ANONYMOUS_TRACKING=true`, and a cloud community gallery unless `PRESENTON_COMMUNITY_ENABLED=false`. | [mixpanel.ts](https://github.com/presenton/presenton/blob/v0.9.13-beta/servers/nextjs/utils/mixpanel.ts) |
| Storage | `DATABASE_URL` takes PostgreSQL, files live below `/app_data`. | [db_utils.py](https://github.com/presenton/presenton/blob/v0.9.13-beta/servers/fastapi/utils/db_utils.py) |
| Memory | 4 GB at least, 8 GB for a small team. | [system requirements](https://docs.presenton.ai/hosting/system-requirements.md) |

### In-repo analogues

- **Header-trust sign-in with an account per person:** [`web-app-bookwyrm`](../../roles/web-app-bookwyrm/) and [`web-app-baserow`](../../roles/web-app-baserow/).
- **Proxy secret beside the identity header:** [`web-app-openclaw`](../../roles/web-app-openclaw/) and [`web-app-snipe-it`](../../roles/web-app-snipe-it/).
- **Gateway consumer with a key of its own:** [`web-app-openclaw`](../../roles/web-app-openclaw/meta/services.yml).
- **Mock model of the role's own, on in one test variant only:** [`svc-ai-freellmapi`](../../roles/svc-ai-freellmapi/meta/services.yml).

## Proposed Decisions

Every row is a proposal of the agent that wrote this file. Nobody has confirmed one yet.

| # | Proposal | Reason |
|---|---|---|
| 1 | Role `web-app-presenton`, canonical hostname `slides.ai.{{ DOMAIN_PRIMARY }}`. | The other AI applications live below `ai.`. |
| 2 | The oauth2-proxy gate lets in the role groups `user` and `administrator` only. | [rbac.md](../contributing/design/iam/rbac.md) restricts AI applications. |
| 3 | A small sign-in bridge maps the person the gate verified to a Presenton account of the same name and creates it on the first visit. | One shared account would show everybody every presentation. |
| 4 | The bridge accepts the identity only together with a secret that the project's proxy sends. | A published port or a neighbour container must not be able to name a person. |
| 5 | Presenton's one administrator is the platform administrator, and the account opens only for a member of the group `administrator`. Every other person gets an ordinary account, other members of that group included. | The database of Presenton allows one administrator. |
| 6 | With SSO off, Presenton's own login with the bootstrap administrator stays in force. `DISABLE_AUTH` is never set. | No variant is open to everybody. |
| 7 | The role declares the provider settings and writes them again on every start. Without a gateway it declares no model, so a provider the administrator entered by hand stays. | Otherwise a rotated gateway key would never reach the application. |
| 8 | The limit is a cap on the output tokens of each model call that writes a presentation. Turning a file into a template keeps the cap of the application. A budget on the key itself needs a change in `svc-ai-litellm` and is left open. | The gateway creates keys without a budget today. |
| 9 | Pictures, web search, chat memory, usage tracking and the community gallery stay off. | Each of them needs a foreign host or a second model. |
| 10 | PostgreSQL comes from the shared service. Mail and cache are not connected. | The application uses neither. |
| 11 | With SSO on the role mounts its own `nginx.conf`, which asks the bridge for the session and publishes neither the application's own sign-in nor its MCP endpoint, API documentation and webhooks. Somebody compares it with the file of the image at every version bump. | The image has no other place where a proxy header can become a session. |
| 12 | A mock model of the role's own runs in one test variant. It is off by default. | The gateway of the test deploys answers one fixed word, which is no outline. |
| 13 | A page loads pictures from the platform alone. With the platform's model an export takes no picture from another host. | The platform's policy allows pictures from every host, and a model or an uploaded file can name one. |
| 14 | The sign-out of the application leads to the logout of the platform. | Presenton ends its own session alone, and the gate opens a new one with the next page. |
| 15 | Exported files are removed after a day, and after two hours when the disk runs full. | Presenton keeps every one of them, and a presentation can be exported again. |
| 16 | Text in an uploaded picture is read with the English language file of the image alone. Files for more languages are left open. | The application loads every other file from a foreign host. |

## Acceptance Criteria

### Role

- [ ] `roles/web-app-presenton/` exists and every role lint passes.
- [ ] The image is pinned by an exact version in `meta/services.yml` and nowhere else.
- [ ] In production the role declares one container, uses the shared PostgreSQL and starts no database, cache or model of its own.
- [ ] The files of the application live in a named volume that the backup covers.

### Sign-in and separation

- [ ] A guest who opens the application is sent to the Keycloak login.
- [ ] A person in neither role group gets HTTP 403 from the gate.
- [ ] A member of the group `user` lands in the application without a second login.
- [ ] A member of the group `user` gets HTTP 403 from the administration API.
- [ ] A person does not see a presentation of another person in the own list.
- [ ] A person who asks for a presentation of another person by its address gets HTTP 404.
- [ ] A request with a forged identity header but without the proxy secret stays signed out.
- [ ] After the platform logout the next visit leads to the Keycloak login again.
- [ ] After the sign-out inside the application the next visit leads to the Keycloak login again.
- [ ] A restart with an unchanged administrator ends no session.

### Model

- [ ] With the mock model, a signed-in person creates a short presentation and downloads a PPTX file that opens.
- [ ] With the gateway deployed, the outline is written by the gateway, and the application asks it with a virtual key of its own.
- [ ] A changed gateway key or model in the inventory is in force after the next deploy.
- [ ] Every model call that writes a presentation carries the output token cap of `meta/services.yml`.
- [ ] Without a gateway the page opens and says that the AI provider is not configured.
- [ ] Without a gateway a provider the administrator entered by hand survives a restart.

### Privacy

- [ ] The browser sends no request to a host outside the platform while a presentation is created and downloaded.
- [ ] The content security policy names no foreign host.
- [ ] A picture of a foreign host does not load in the page.
- [ ] With the platform's model a PPTX export takes no picture from another host.
- [ ] The text of an uploaded picture is read without a foreign host.

### Operation

- [ ] The container reports healthy in compose and in swarm.
- [ ] The container reports unhealthy when the API is down.
- [ ] The dashboard shows a tile for the application.
- [ ] `meta/variants.yml` covers all shared services on, SSO with the mock model, and SSO off without a model.
- [ ] A second deploy with the same inventory changes nothing.
- [ ] Exported files older than a day are gone after the next clean-up, and younger ones stay.

## Out of Scope

- Pictures from a model or a stock photo service.
- Registering the MCP endpoint of Presenton.
- A budget per person or per key in `svc-ai-litellm`.
- The choice between a local and a remote model. The gateway makes it for every application, and without a local model it passes the text on to a remote provider.

## Validation Apps

```bash
make compose-deploy mode=initialize apps=web-app-presenton full_cycle=true
```
