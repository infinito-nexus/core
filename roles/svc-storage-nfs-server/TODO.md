# TODO

- [ ] Add `tests/e2e/cli/test.sh` plus `templates/test.env.j2` and run BOTH flavors through it:
  - kernel: needs a real host (kernel nfsd wedges in privileged DinD).
  - ganesha: userspace, runs in the swarm DinD test node.
