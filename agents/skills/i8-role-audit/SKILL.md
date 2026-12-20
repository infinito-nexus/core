---
name: i8-role-audit
description: >
  Audit a repository for Infinito.Nexus roles: roles outside an i8-role-*
  repository, web-app-cst- names, a missing or wrong infinito.yml, caller hash
  drift, a missing licence, mapping violations and name collisions. Trigger
  before a role moves or is submitted. Infinito.Nexus specific.
routines:
  - role_audit
---

Follow the instructions from AGENTS.md, then audit the given repository by following the `role_audit` routine exactly (run `python -m agents.routines show role_audit` to print its ordered steps). That routine is the source of truth; this skill only routes you there. Begin by clarifying every open requirement with the `kvb-think-listen` skill (escalating any root-cause or design question you are not ~99% sure of to the `kvb-think-dialectic` skill), then work under the `kvb-org-robot` skill.

A misplaced role moves through `i8-role-create` with the `--from <path>` the finding prints; a `web-app-cst-*` finding proposes the rename, and the role keeps pulling with a deprecation warning until it migrates. The task is finished only when the audit exits 0 on the repository root.
