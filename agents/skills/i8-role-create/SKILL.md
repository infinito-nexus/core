---
name: i8-role-create
description: >
  Create an Infinito.Nexus role in its own i8-role-<name> repository, rendered
  from a manifest, or move an existing role there (--from <path>). Trigger when
  a new external role is needed or audit reports a misplaced role.
  Infinito.Nexus specific.
routines:
  - role_create
---

Follow the instructions from AGENTS.md, then create the role repository by following the `role_create` routine exactly (run `python -m agents.routines show role_create` to print its ordered steps). That routine is the source of truth; this skill only routes you there. Begin by clarifying every open requirement with the `kvb-think-listen` skill (escalating any root-cause or design question you are not ~99% sure of to the `kvb-think-dialectic` skill), then work under the `kvb-org-robot` skill.

The role name must be free: no in-tree role and no entry of `meta/official_roles.yml` may hold it or its entity name. The licence is a mandatory SPDX id the owner names; never pick one. With `--from <path>`, as `i8-role-audit` prints it, take the name, type and description from the existing role at `<path>`, render the repository, copy the role's files over the rendered `roles/<role>/` and audit again. The task is finished only when the audit of the rendered root reports no findings and the owner holds the printed `gh repo edit --add-topic` step.
