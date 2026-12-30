# Crawler protection

## Description

Keeps public applications fast for people while crawlers read them. All visitors without a sign-in share one common limit per application, and an application can put a short check page before its pages. Neither part touches a signed-in person, and the check page never stands before git, feeds, federation, health checks or the sign-in.

## Overview

Crawlers come from hundreds of networks and ask for a few pages each, so a limit per address alone stops nothing. This role runs inside the front proxy ([svc-prx-openresty](../svc-prx-openresty/README.md)) and looks at the sum instead. [svc-stack](../svc-stack/README.md) includes it for every vhost of an application whose `meta/services.yml` carries a `crawlers` block with one of its two parts on; every other vhost stays as it is.

```mermaid
flowchart TD
    A[Request] --> W{Which way?}
    W -- open --> APP[Application]
    W -- "sign_in, machines, pages" --> C{Cookie or token of a sign-in?}
    C -- yes --> Q{The application says: signed in}
    Q -- yes --> APP
    Q -- no --> V[Visitor]
    C -- no --> V
    V --> K{Page, check on and not passed?}
    K -- yes --> CHECK[Check page]
    K -- no --> L{Room in the limit of this way?}
    L -- yes --> APP
    L -- no --> BUSY[Busy page, status 429; git gets 401]
```

## Features

- **Common limit:** one counter per application and way, for all visitors together. Over it a visitor gets status 429, `Retry-After` and a page in the language of the browser with the way to sign in.
- **Share of one address:** a single address uses up at most `share_percent` of a limit, so one visitor cannot shut out the others. An IPv6 network of 64 bits counts as one address. People who reach the proxy under one address, such as an office or everybody on the onion, have that part together.
- **git in a full limit:** git sends its password only when it reads status 401. So the addresses in `session.challenge` answer 401 instead of 429: git with a password signs in and goes on, git without one stops. This holds for every credential `session.questions.authorization` knows.
- **Check page:** [Anubis](https://github.com/TecharoHQ/anubis) lets the browser solve a small sum once and remembers it for seven days, or until Anubis starts anew or the address of the visitor changes, as on the way with a phone. Without JavaScript the page offers the sign-in, which leads back to the wanted page. Search engines pass when their published addresses prove them, never by their name. The page has a limit of its own, since every check costs memory for half an hour.
- **Machines first:** what an application lists as `machines` never meets the check page and has a limit of its own. For Gitea these are git, the API and its description, federation, sitemaps, health checks, well-known addresses, public keys, attached files, badges and the feeds of people, repositories, releases and tags. The feed of a single branch belongs to its pages.
- **Safe when a part fails:** without the check page visitors go on to the common limit and the proxy logs the fault. When the application gives no answer, people it knew within the last hour stay signed in, and nobody new counts as signed in.

## How the proxy knows a signed-in person

A cookie or a header proves nothing by being there, because anybody can invent one. Only the application can tell, so the proxy asks it:

1. The proxy takes the `Authorization` header of the request, or, without one, the cookies named in `session.cookies`. A request with neither is a visitor. No other header counts.
2. It looks up the SHA-256 digest of the application, the kind and the value in its memory. A known answer is used for `memory.signed` seconds, a refusal for `memory.visitor` seconds.
3. Without an answer it sends the application a `GET` for the address in `session.questions`, with that one cookie or header and nothing else of the visitor. Only a status listed in `signed_in` counts as a sign-in.
4. The answer of the application, its cookies included, never reaches the visitor.

What follows from it:

- A wrong token beside a good cookie is a visitor, since the application itself would refuse that request.
- Unknown cookies share one budget of `questions`, unknown passwords and tokens a smaller one, and a single address gets only its `share_percent` of both. So invented credentials cost the application no more than these budgets. A credential the application accepted within `memory.known` seconds is asked about outside them and once at a time.
- When a budget is empty or the application gives no answer, a new credential stays unclear. Its request takes the way of a visitor, but the refusal is not remembered. An attack from many addresses at once can bring people into this state who were away for more than an hour.
- A request with a password (`Basic`) is never `open`. It counts as `machines`, so nobody guesses passwords without a limit.
- After a sign-out the old cookie stays free of the limit for at most `memory.signed` seconds. It opens nothing: the application still refuses it.
- An address counts as `open`, `sign_in` or `machines` only when its raw and its decoded form both match, so an encoded detour stays a page.
- Behind the sign-in proxy (`sso` with flavor `oauth2`) a location is guarded by that proxy already and carries no limit.
- Everybody who holds a valid session shares its freedom. An account that crawls is a matter for the application, and so is an account it has blocked: it gets nothing but the page that says so.

## Settings

The block `crawlers` of the primary entity in `meta/services.yml`. Without it an application is not protected. A block has to be complete: a missing, unknown or contradicting key stops the deploy.

| Key | Meaning |
| --- | --- |
| `limit.enabled` | Switches the common limit. |
| `limit.<way>.rate`, `.burst` | Requests per second and the reserve above it, for `pages`, `machines` and `sign_in`. |
| `check.enabled` | Switches the check page before `pages`. It starts Anubis beside the front proxy. |
| `session.cookies` | Cookies that carry a session. |
| `session.remember` | Cookies from which the application makes a new session at its sign-in; a `GET` with one goes there first. |
| `session.sign_in.path`, `.argument` | Address of the sign-in and the argument that names the way back. |
| `session.questions.cookie`, `.authorization` | `path` to ask about a cookie or a header, and the statuses in `signed_in` that mean yes. |
| `session.challenge.realm`, `.paths` | Addresses of clients that send their password only after status 401, and the realm the application names there. |
| `ways.open`, `.sign_in`, `.machines` | Patterns on the path, each starting with `^/`. The first match counts; everything else is `pages`. |
| `ways.queries` | Pairs of `query`, a whole query string, and `path`, a pattern. A `GET` that matches both belongs to `machines`. |

Choose for `questions` addresses that are cheap for the application and refuse every invented credential, also when the application hides all pages from visitors. List as `open` only what is cheap to serve: files, and ways whose clients bring a token the question would not know. `meta/legal.yml` of the application has to declare the two cookies of the check page.

To switch the check page on for Gitea, set in the inventory:

```yaml
applications:
  web-app-gitea:
    services:
      gitea:
        crawlers:
          check:
            enabled: true
```

The seconds, the budgets and the share that hold for all applications live in [meta/services.yml](meta/services.yml).

## Visitor data

| Place | What it holds | How long |
| --- | --- | --- |
| Memory of the proxy | Digests of credentials, no cookie | One hour at most |
| Memory of the proxy | The address of a visitor beside the counter of its share | Until the share is full again: `burst` divided by `rate`, and one second. For Gitea 51 seconds at most |
| Access log and error log of the proxy | The same as before, addresses included. The question to the application writes no line. | Seven days, see [sys-svc-journalctl](../sys-svc-journalctl/README.md) |
| Memory of Anubis | The address of a visitor who gets the check and the start of the browser name. Not the page the visitor came from. | 30 minutes |
| Log of Anubis | Warnings and faults. No line for a visitor whose check goes well. | Seven days, in the same journal |
| Browser: `techaro.lol-anubis-cookie-verification-*` | Number of the running check | 30 minutes |
| Browser: `techaro.lol-anubis-auth-*` | Proof of the solved check, with a digest of the address of the visitor | Seven days |

## Further Resources

- [Requirement and rejected ways](../../docs/requirements/README.md)
- [Anubis documentation](https://anubis.techaro.lol/)
