---
name: i8-iterate-swarm
description: >
  Iterate on an Infinito.Nexus swarm deploy of a role through Act and the swarm-*
  make targets. Use when iterating, debugging, or redeploying a role in swarm
  mode, when an act-swarm run fails, or before any swarm redeploy. Infinito.Nexus
  specific.
routines:
  - iterate_swarm
---

Follow the instructions from AGENTS.md, then follow the `iterate_swarm` routine exactly (run `python -m agents.routines show iterate_swarm` to print its ordered steps). That routine is the source of truth; this skill only routes you there.

Begin by clarifying every open requirement with the `kvb-think-listen` skill (escalating any root-cause or design question you are not ~99% sure of to the `kvb-think-dialectic` skill), then work under the `kvb-org-robot` skill. Completion gate: the role is green end-to-end in swarm, proven by a fresh `make swarm-zombie app=<app>` without `keep=true`; a green `make swarm-role-sync` on the kept cluster only shortens the loop and never closes it. For a full web-app change also drive it through compose via the `i8-iterate-compose` skill until green in BOTH modes.

When the runner pool serves the deploy (`INFINITO_DEPLOY_VIA_POOL=true`), every deploy of the iteration runs with `hold=true`, the iteration works against that held job stack through `job=<id>`, and it ends with `make runner-release job=<id>`.

## HA database lab

The HA form of the central database engines needs its own lab: 3 managers and 1 spare worker plus the backup host, from [ha.override.yml](../../../compose/swarm/ha.override.yml) when `INFINITO_SWARM_DB_TOPOLOGY` is `ha`.
`swarm-zombie` always builds the standalone lab (1 manager, 2 workers); the HA lab comes from the deploy matrix rows whose `db_topology` is `ha` and from the failover suite of [utils/failover](../../../utils/failover/__main__.py).

- `make act-swarm-data engine=<postgres|mariadb|redis|openldap>` runs the failover CI job for one engine through Act and keeps its lab up as cluster `data-<engine>`.
- `part=<in-place|rebuild|resize>` picks the suite part (default `in-place`); `only="<scenario> ..."` runs only the named scenarios.
- `make act-swarm-data-rerun engine=<engine>` reruns scenarios on the kept lab without bring-up or deploys, so you MUST prefer it over a new `act-swarm-data` run once the lab is up.
- `make test-swarm-data engine=<engine>` runs the suite on the host without Act; `keep=true` keeps the lab.
- Inspect the lab with `make swarm-exec` / `make swarm-shell name=data-<engine>`, then release it with `make swarm-down name=data-<engine>`.
