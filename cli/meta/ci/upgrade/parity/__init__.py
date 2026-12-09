"""Compare the files an upgrade renders with the ones the release rendered.

The upgrade leg deploys the release, then deploys this commit over it with
Ansible's ``--diff``. Every rendered file that changed prints its diff in the
sync pass of that second deploy; this package reads those diffs back.

Single responsibility per module:

- `diffs`  — deploy log -> the net line changes per file of its last sync pass.
- `scheme` — the release's and this commit's network listings -> the subnet
  moves, and an IPv4 literal translated along them.
- `allow`  — the allowlist of changes the requirement expects, by kind.

CLI: `python -m cli.meta.ci.upgrade.parity --log ... --networks-before ...
--networks-after ... --allow ...`.
"""
