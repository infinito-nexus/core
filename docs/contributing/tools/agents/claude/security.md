# Claude Code Security Assumptions 🛡️

This page enumerates the trust assumptions that the Claude Code configuration in [`.claude/settings.json`](../../../../../.claude/settings.json) relies on. If any assumption becomes false on a given host, the corresponding rule in [settings.md](settings.md) or [sandbox.md](sandbox.md) MUST be re-evaluated before Claude Code is started. This file is the single reference for the architectural reasoning. Per-rule tables in the neighbouring pages summarise the mechanics and link here for the full argument.

For the rule catalog itself, see [settings.md](settings.md). For the OS-level sandbox configuration, see [sandbox.md](sandbox.md). For the overview of every place agent work runs, see [zones.md](../zones.md). For general agent workflow rules shared across all agents, see [common.md](../common.md).

## Two-Layer Containment 🏗️

Claude Code safety rests on two layers.

The **OS-level sandbox** (`sandbox.*` block) is the primary containment. Every Bash command runs inside `bwrap` on Linux or `sandbox-exec` on macOS and is confined by filesystem and network rules. The sandbox itself bounds the blast radius of Bash rather than a per-command allowlist.

The **permission lists** (`permissions.{allow,ask,deny}`) are the policy gate that decides whether the agent may attempt a tool call at all. The `allow` list covers non-Bash tools plus the wildcard `Bash(*)`, delegating real gating to `ask` and `deny`. The `deny` list applies as an unconditional hard block. The `ask` list pauses for operator confirmation.

The split means contributors do not need to extend the allowlist for every new shell command: `Bash(*)` already covers them, and sandbox confinement bounds the blast radius. The `deny` list catches the small set of operations whose blast radius is destructive even within the sandbox. For example, `rm -rf .` would still erase the working tree and `.git/` because `.` is writable under `allowWrite`, so the `rm -rf*` deny rule closes that gap.

## Assumption 1: The sandbox backend is installed and functional ⚙️

The Bash auto-allow path trusts the OS sandbox to confine commands. A missing or broken sandbox backend would cause auto-allow to approve unconfined commands.

**Mitigation:** `sandbox.enabled: true` with `sandbox.failIfUnavailable: true` refuses to start when the backend is unavailable. `sandbox.allowUnsandboxedCommands: false` rejects the `dangerouslyDisableSandbox: true` tool parameter, so there is no per-call escape.

**If violated:** Every Bash command runs unconfined on the host. Contributors MUST install the sandbox backend rather than weaken these flags. See the installer section in [sandbox.md](sandbox.md).

## Assumption 2: `sandbox.filesystem.allowWrite` is the authoritative write boundary ✍️

Path-scoped write restrictions inside `permissions.allow` entries (for example a hypothetical `Bash(tee /tmp/*)` rather than `Bash(*)`) add no security on top of the sandbox. The sandbox enforces write scope at the syscall layer, so any path outside `allowWrite` fails with `EROFS`.

**Enabled by this:** The allow list uses the broad wildcard `Bash(*)` without maintaining narrow path lists. The single source of truth for writable paths is `sandbox.filesystem.allowWrite` in [sandbox.md](sandbox.md).

**If violated:** If a contributor widens `allowWrite` (for example by adding `~/` or `/`), the broad allow rules become genuinely broad. Changes to `allowWrite` SHOULD be reviewed with the same scrutiny as a `deny` rule.

## Assumption 3: The host runs only test workloads 🧪

The `Bash(*)` allow grants broad access to the `docker` CLI (alongside every other shell command) under the assumption that no production containers share the host. Non-mutating-image subcommands (`rm`, `kill`, `stop`, `system prune`, `volume rm`, `cp`) can disrupt or destroy container state. Under test-only usage, the blast radius is bounded to ephemeral state that can be recreated from the compose stack.

**Mitigation:** Image-level mutation (`run`, `build`, `push`, `login`) and their synonyms (`docker container run`, `docker image build`, `docker buildx build`, `docker image push`) still route through `ask`, so the operator reviews them before they execute.

**If violated:** Running Claude Code on a host with production containers exposes those containers to disruption. A contributor on such a host SHOULD add read-only-narrowing `docker *` ask/deny entries in `.claude/settings.local.json` before starting a session.

## Assumption 4: Operators review `ask` prompts before approval 👀

Every rule in `permissions.ask` assumes the operator reads the prompt and confirms the action matches intent. Rules in `ask` are NOT a hard barrier. They are a speed-bump that converts automatic execution into a deliberate decision.

**Protected by this:** `docker run*`, `docker build*`, `docker push*`, `docker login*`, every mutating `gh` verb, and a `gh api` call with a method or body flag after the path. Each would be destructive or externally visible if executed without review.

**If violated:** Blind-approving `ask` prompts defeats the policy layer entirely. Operators MUST treat every `ask` prompt as a code-review checkpoint.

## Assumption 5: DinD ask-gates are comfort thresholds, not hard barriers 🐳

The `ask` rules on `docker run*` / `docker build*` / `docker push*` / `docker login*` only catch the outermost invocation. Because the project uses Docker-in-Docker (for example `docker exec <helper-container> docker run ...`), a `docker run` invoked inside an exec'd helper container bypasses the ask-gate. The helper container has its own Docker daemon or a bind-mounted host socket, so the inner `docker run` executes directly.

**What this means:** The ask-gate on image-level mutation is a convenience for the common case, not a guarantee.

**If violated:** An invocation of `docker exec <container> docker run --privileged -v /:/host ...` escapes the sandbox without triggering the ask-gate. There is no automated mitigation for this path. Protection relies on the shell-loop deny rule, the `sudo*` deny rule, and operator review of any command that contains nested `docker`.

## Assumption 6: Access to `/var/run/docker.sock` equals host root 🔓

The sandbox has `sandbox.network.allowAllUnixSockets: true` so that normal workflow tools (`docker`, `systemctl`, language servers) continue to work. Any command that reaches `/var/run/docker.sock` can request a container with `-v /:/host --privileged`, which the Docker daemon executes as root and mounts the host filesystem. The sandbox's `allowWrite` does NOT protect against this path because Docker is a trusted service on the other end of the socket.

**Mitigation:** `docker run*` and its synonyms are in `ask`, so the operator reviews them (subject to Assumption 5). The `deny` list blocks `sudo*`, so direct privilege escalation via `sudo` is unavailable.

**If violated:** This is the baseline cost of allowing Docker at all. Contributors on hosts where this cost is unacceptable SHOULD disable Docker socket access locally by denying `/var/run/docker.sock` in `.claude/settings.local.json`, accepting that `docker` commands will stop working.

## Assumption 7: The `Makefile` is peer-reviewed and trusted 🔧

The `Bash(*)` allow lets the agent run any Makefile target without prompting. The `Makefile` is checked into git and reviewed on every pull request, so targets themselves are trusted. Every action a target performs still runs inside the sandbox.

**Mitigation:** Targets still cannot bypass `allowWrite`, `allowedDomains`, or the `deny` list. A malicious target that called `rm -rf .` would be stopped by the `rm -rf*` deny rule.

**If violated:** A compromised `Makefile` could chain multiple non-blocked destructive calls. The mitigation is the normal code-review process for pull requests.

## Assumption 8: Shell control-flow loops are never necessary 🔁

[AGENTS.md](../../../../../AGENTS.md) forbids `for` / `while` / `until` loops in Bash invocations, and `Bash(for *)` / `Bash(while *)` / `Bash(until *)` are in `deny` to enforce the rule. Every task has a flat-form equivalent: a single `grep` with multiple file arguments, `xargs`, a recursive glob, or a dedicated tool.

**Why this matters:** Loops can hide destructive operations (for example `for f in $(ls); do rm "$f"; done`) behind a single approval step. The deny rule converts a rule violation into a hard failure, so the agent receives concrete feedback and refactors to the flat form.

**If violated:** The attempt fails, the agent sees the error, and typically refactors within one retry. No host-level exposure.

## Assumption 9: `denyRead` lists every credential directory 🔐

The sandbox's `denyRead` list (`~/.aws`, `~/.config/gcloud`, `~/.docker/config.json`, `~/.git-credentials`, `~/.gnupg`, `~/.kube`, `~/.netrc`, and the default private keys under `~/.ssh`) is the primary mechanism that prevents the agent from reading host credentials. Every credential store an operator uses on the host is assumed to be covered, **with the documented exceptions of the rest of `~/.ssh`** (see Assumption 10) **and `~/.config/gh`**, which `gh` needs on every call.

**If violated:** A credential directory not listed in `denyRead` (for example `~/.azure`, `~/.doctl`, `~/.config/op`) is readable by the agent, and its contents can leak into the transcript. Contributors adding a new credential store MUST extend `denyRead` in the same commit.

## Assumption 10: `~/.ssh` stays readable except for the default private keys 🔑

`git fetch` and `git ls-remote` over SSH need `ssh(1)` to read `~/.ssh/known_hosts` and `~/.ssh/config`. With the whole directory in `denyRead`, `ssh` fails with `Host key verification failed`. `denyRead` therefore lists only the default private key files, and `ssh` authenticates through the agent socket named in `SSH_AUTH_SOCK`, which `allowAllUnixSockets: true` keeps reachable. [AGENTS.md](../../../../../AGENTS.md) forbids every push from a local session, so pushes stay with the operator; Assumption 11 names what enforces it.

**Cost:** The agent can authenticate with every key loaded into the SSH agent, although it cannot read the key itself. A private key stored under a non-default file name stays readable.

**If violated:** Without a running SSH agent, SSH fetches inside the sandbox fail with `Permission denied (publickey)`; load the key into an agent or fetch over HTTPS. A contributor whose key uses a non-default file name MUST add that path to `denyRead` in `.claude/settings.local.json`.

## Assumption 11: GitHub protects `main`, not the push rules 🚢

A cloud session commits on a branch of its own and hands it over with a push. Nobody answers a prompt there, and a rule cannot carry an exception for one kind of session. [`.claude/settings.json`](../../../../../.claude/settings.json) therefore has no `ask` rule on `git commit` and denies only pushes that name `main`, `master` or a version tag such as `v1.2.3`, force, delete a branch, name no branch, write to a branch of an update bot, quote an argument, spell out a ref or go through a wrapper such as `pkgmgr push`. The branch protection of `main` on GitHub is what refuses every other way to the default branch. It does so only for an account that is not on its [bypass list](../../github/branch/security.md#bypass-).

**Cost:** The patterns read the text of a command. They let a commit without a question and a push of any other branch from a local session pass, they cannot tell a tag without the leading `v` from a branch in `git push origin <name>`, and they do not see that a pushed branch changes a workflow, which GitHub runs with the secrets of the repository. For all of these the rules in [AGENTS.md](../../../../../AGENTS.md) are what binds the agent. An operator who wants the locks on their own machine adds `Bash(git push*)` to `permissions.deny` and `Bash(git commit*)` to `permissions.ask` in `~/.claude/settings.json`.

**If violated:** In a repository without branch protection, or with the login of an admin who may bypass it, an agent with push credentials can change the default branch. A fork MUST protect its default branch before it lets cloud sessions push.

## Assumption 12: A program answers prompts in the cloud 🤖

Rules cannot tell a cloud session from a local one, a hook can. In the cloud the `PermissionRequest` hook answers every prompt with [cloud_permission.py](../../../../../utils/claude/cloud_permission.py): it allows what it recognises as one single commit or as a command that only reads from GitHub, and refuses the rest. This trusts the program to recognise a reading command from its text. It therefore accepts plain and quoted words, a silenced or joined error output and a fixed list of text filters, and refuses every other shell syntax.

**Mitigation:** `deny` rules come before the hook. The program is in `ask` for the edit tools and in `denyWrite` for shell commands, and its unit test holds a list of calls that must be refused. The timeout of the Bash tool ends a filter that runs without end.

**If violated:** A call that writes to GitHub runs without a click, with the rights of the login of that session. Assumption 11 still protects the default branch.

## Updating Assumptions 🧹

When adding a rule to [settings.md](settings.md) or [sandbox.md](sandbox.md) that relies on a novel trust premise, add a numbered assumption here rather than duplicating the reasoning in the rule's rationale column. Per-rule rationales SHOULD stay short (one to two sentences) and link back to this page for the full argument.
