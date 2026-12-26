# Presenton

## Description

[Presenton](https://presenton.ai/) turns a few sentences into a first draft of a presentation. A person types what the talk is about, picks a template, corrects the outline, and downloads the slides as PPTX or PDF.

## Overview

This role runs the official image of the pinned release behind the platform proxy. The text goes to the platform's own model gateway. With a local model behind that gateway it stays on the platform. A gateway without a local model passes the text on to the remote provider it is set up with. Presentations live in the shared PostgreSQL and in the `presenton_data` volume, and both are part of the platform backup.

### Single sign-on

Presenton has accounts of its own and speaks no OIDC. With Keycloak in the deployment the oauth2 gate guards the whole domain, and only the `user` and the `administrator` role group of this role pass it. The mounted [`server.py`](./files/python/server.py) then opens the session of the person the gate names, and creates an ordinary account on the first visit. Nobody types a second password.

**People do not see each other's presentations.** Every person has an account of their own, and Presenton answers a request for a foreign presentation with 404.

Presenton knows exactly one administrator. That is the platform administrator, and the account opens only while its owner is in the `administrator` role group. Without that group the platform administrator sees Presenton's own sign-in form, which no password opens. Every other member of the group works with an ordinary account. When the platform administrator gets a new name, remove the ordinary account of that name first. Otherwise Presenton does not start.

The role groups decide who gets in. *Settings*, *Admin* inside Presenton neither lets a person in nor keeps one out, and API keys made there do not work from outside. When a person leaves, delete their account there as well.

*Sign out* inside Presenton ends the platform session, like the platform's own logout.

With SSO on, the role mounts its own [`nginx.conf`](./templates/nginx/nginx.conf.j2) in place of the image's. It asks the sign-in bridge before every page and does not publish Presenton's own sign-in, MCP server, API documentation and webhooks. It is a changed version of [Presenton's own file](https://github.com/presenton/presenton/blob/v0.9.13-beta/nginx.conf) (Apache-2.0). Compare it with the image's own file at every version bump, and check that [`server.py`](./files/python/server.py) and [`chromium.sh`](./files/shell/chromium.sh) still fit.

Without Keycloak Presenton shows its own sign-in form. The platform administrator signs in there and adds accounts under *Settings*, *Admin*.

### Language model

With LiteLLM in the deployment Presenton uses the shared gateway with a virtual key of its own. `services.presenton.llm_max_output_tokens` caps the answer of each model call while a presentation is written. Turning an uploaded file into a template keeps Presenton's own cap.

The role writes these settings at every start, so a value changed under *Settings* is back after the next one. Without the gateway the role writes no model. The administrator then lands on the model settings, and everybody else reads that the administrator has to configure a provider. A provider the administrator enters there by hand stays. Text then goes to that provider. The first two offers there, *Presenton Cloud* and *ChatGPT*, are foreign services. Choose *Local* or *AI Providers* for a model of your own.

When the gateway leaves the deployment later, remove it under *Settings* as well.

### Pictures, web search and statistics

Generated pictures and web search are off, because both would send text to a foreign service. The slides use the pictures of the templates, and a person can upload pictures of their own. The usage statistics of the maker are off too.

The [browser script of the role](./templates/javascript.js.j2) lets a page load pictures from the platform alone. The browser that renders an export gets the start options of [`chromium.sh`](./files/shell/chromium.sh) and reaches its own container alone. With the gateway, the servers in the container fetch no picture from another host either. A picture linked from another host therefore stays empty on the page, and with the gateway in the exported file too. Upload the picture instead.

Text in an uploaded picture is read with the English language file of the image, whatever language the presentation has. Letters with accents come out wrong, single words with them go missing, and other scripts are not recognized. Correct the outline in that case. Without this setting the application loads a file per language from a foreign host.

### Exported files

Presenton keeps a copy of every downloaded file. The [garbage collector](./files/shell/garbage_collector.sh) removes copies older than a day, and copies older than two hours when the disk runs full. The presentation itself stays and can be exported again.

Restore the volume and the database from the same backup. The volume holds the name of the administrator, and the database holds the accounts.

### Test model

`services.mock` is off and stays off in production. One test variant switches it on: a small server in the same image answers every question with one known sentence, so the browser test can check the downloaded file word for word.

## Features

- **Draft from a few sentences:** Outline, slides and notes come from the model behind the platform's gateway.
- **Templates:** The bundled templates and a slide editor for the last touches.
- **Export:** PPTX and PDF, rendered on the server.
- **Separate accounts:** Every person sees their own presentations alone.

## Further Resources

- [Presenton](https://presenton.ai/)
- [Upstream repository](https://github.com/presenton/presenton)
- [Upstream documentation](https://docs.presenton.ai/)

## Persona contract opt-outs

- `biber` holds no role group of this role, so the gate refuses the persona. [`test-rbac.js`](./tests/e2e/playwright/test-rbac.js) covers the refusal, and the visit after joining the `user` group.
- `administrator` is blocked in the variant without SSO. That variant has no model, so the sign-in ends on the model settings, whose "Sign in with ChatGPT" button the shared flow reads as a failed login. [`test-no-model.js`](./tests/e2e/playwright/test-no-model.js) signs in there instead.
