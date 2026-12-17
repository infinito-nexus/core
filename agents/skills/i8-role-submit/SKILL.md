---
name: i8-role-submit
description: >
  Submit an i8-role-<name> repository to the official catalog: audit and
  verify it at its release tag, write its meta/official_roles.yml entry and
  prepare the core pull request. Trigger when a role repository has a green
  verify run at a tag. Infinito.Nexus specific.
routines:
  - role_submit
---

Follow the instructions from AGENTS.md, then submit the role by following the `role_submit` routine exactly (run `python -m agents.routines show role_submit` to print its ordered steps). That routine is the source of truth; this skill only routes you there. Begin by clarifying every open requirement with the `kvb-think-listen` skill (escalating any root-cause or design question you are not ~99% sure of to the `kvb-think-dialectic` skill), then work under the `kvb-org-robot` skill.

The submit CLI writes the entry and opens nothing itself; never push. Hand the entry to the owner for the pull request on core through `i8-pull-request`; core's submission job checks tag, commit, licence, audit, verify run and hashes, and a maintainer merges. The task is finished only when the owner holds the entry and its pull request is prepared.
