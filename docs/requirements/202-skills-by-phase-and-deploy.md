# 202 - Skills by Phase, a Checked Deploy and One Command Line

## User Story

As a maintainer, I want the project's skills to follow the way of a change from the plan to the server, and every step a machine can decide to be a tested command, so that agents read less, a deploy to a real server is checked before it starts, and the same action exists only once.

## Context (2026-12-27)

Measured on the release 18 candidate:

- 50 skills hold about 28,500 tokens of text. Their descriptions alone cost about 2,700 tokens in every session. 28 of them repeat the same closing paragraph and 42 the same opening sentence.
- The `Makefile` has 190 targets on 1,441 lines. 16 are used by a workflow, 31 are named nowhere, 32 only in documentation and tests. 37 pass on to one Python command, 86 to one shell script.
- `infinito <group> <command>` exists already and loads `.env` itself, so a skill can name it without `make`.
- No skill covers a deploy to a real server. `cli.administration.inventory.validate` checks an inventory, `cli.administration.deploy.dedicated` runs the deploy, and nothing connects the two with the state of the server or its backup.

## Decisions (operator-confirmed 2026-12-27; do not re-litigate)

| Topic | Decision |
| --- | --- |
| Order | Skills are named after the phases plan, build, test, land, release, deploy. |
| Clicks | A deploy asks three times per server: before the check, before the backup, before the rollout. |
| Commands before prose | What a program can decide is a tested command. A skill keeps only what needs judgement. |
| Makefile | Most targets go. Skills name `infinito` commands directly. |
| Merge | The pull request opens now and merges after release 18. |

## Approach

```mermaid
flowchart LR
  plan --> build --> test --> land --> release --> deploy
  subgraph deploy to one server
    check["infinito deploy check"] -->|report: ready| backup["infinito deploy backup"]
    backup -->|copy opened on another machine| run["infinito deploy run"]
    run -->|probes red| recover["infinito administration recover"]
  end
```

### Deploy

- `infinito deploy check` reads the inventory and one server and writes a report. It changes nothing.
- `infinito deploy backup` takes a fresh backup of that server, copies it to another machine and opens the copy once.
- `infinito deploy run` starts `cli.administration.deploy.dedicated` for the whole server and probes it afterwards.
- Reports lie outside the repository, below the state directory of the user, readable only by the user. Host names, inventory contents and results never enter the repository, a log of a workflow or an issue.

### One command line

- A family of targets that differ only in a word becomes one command that reads the choices from the folder: `infinito lint <linter>`, `infinito test <kind>`, `infinito install <tool>`, `infinito swarm <action>`.
- A shell script stays where it is the shortest way. It is not rewritten for its own sake.
- These targets stay, because people type them before anything is installed or every day: `help`, `install`, `setup`, `dotenv`, `autoformat`, `lint`, `test`, `quality`, `clean`, `compose-up`, `compose-down`, `compose-deploy`, `compose-exec`, `infra-up`, `infra-update`, `worktree-up`, `worktree-down`, `environment-bootstrap`, `environment-teardown`.

## Acceptance Criteria

### Skills

- [ ] Every skill name starts with its phase or belongs to the short list of skills that serve all phases, and a lint names every skill that does neither.
- [ ] No more than 27 skills are offered to an agent on its own.
- [ ] An old skill name still leads to its successor until the next major release and adds nothing to the text an agent loads at the start of a session.
- [ ] The opening and closing instructions all skills share stand in one place.
- [ ] The descriptions together stay below 1,400 tokens and the texts together below 14,000, measured by `infinito agents skills`, which a lint runs and which leaves old names out.
- [ ] A skill that names a command names one that exists, checked by a lint that resolves it through the discovery of the command line.

### Deploy

- [ ] The deploy skill hands over three commands per server, one after the other: the check, the backup and the rollout.
- [ ] Each of the three commands also works without an agent. On a real server a person starts it, and that start is the click: the skill hands the command over and never starts it.
- [ ] `infinito deploy check` reports the keys of an inventory that the checked out version renamed or removed.
- [ ] It reports missing required values.
- [ ] It reports roles of the inventory that no longer exist.
- [ ] It reports pinned credentials that have to be renewed.
- [ ] It reports port collisions.
- [ ] It reports the free space and the operating system of the server.
- [ ] It reports databases of the server that need an upgrade.
- [ ] It reports networks of the server that collide with the new ones.
- [ ] It reports the age and size of every kind of backup of the server.
- [ ] It names every step of the upgrade notes that a person has to do for this server, and is not ready while one of them is open.
- [ ] The report is bound to the commit, the contents of the inventory and the server. `infinito deploy run` refuses a report that is missing, failed, older than 24 hours or bound to anything else.
- [ ] `infinito deploy backup` fails when a kind of backup is missing, empty or cannot be opened on the other machine. An empty list of kinds is a failure.
- [ ] `infinito deploy run` refuses to start without an opened copy that is younger than the report.
- [ ] After the rollout a probe fails when a container of the server is not healthy.
- [ ] A probe fails when a page of the server does not answer.
- [ ] A probe fails when the test account cannot sign in. Apart from this sign-in the probes only read.
- [ ] A failed probe ends with the command that restores the server, and nothing is restored without a click.

### Makefile and scripts

- [ ] The `Makefile` holds no more than 20 targets, and a lint keeps that number.
- [ ] The table of the pull request names for every removed target its successor or the reason why it needs none.
- [ ] No file names a removed target, apart from finished requirements and the changelog.
- [ ] No check, test or linter that ran in a workflow before is missing afterwards, shown by the list of commands of one full run before and after.
- [ ] No shell script is left that nothing names.
- [ ] The permission list for agents covers the new commands. Its change is made by the operator.

### Tests

- [ ] Each rule of `infinito deploy check` has a unit test with an inventory or server state that breaks it and one that does not.
- [ ] The refusals of `infinito deploy run` are tested for each reason.
- [ ] One workflow deploys a server through all three commands in a container, from the last release to the current commit.

## Out of Scope

- Changing what a role deploys.
- Rolling out more than one server in one command.
- Skills of other repositories.

## Validation Apps

- `web-app-dashboard`, `web-app-gitea` and `svc-db-postgres` for the deploy workflow: a page without data, an app with data and a sign-in, and a database with an upgrade.
