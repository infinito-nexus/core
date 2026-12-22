# 153 - Hermes Terminal Modes with a Boundary Guard

## User Story

As the operator of a walle instance, I want to choose in the inventory whether Hermes' terminal stays in its sandbox, works inside its Incus instance as a plain user, or works there as root, so that Hermes can act fully autonomously inside the instance when I decide so, while the default stays as safe as today and no host without an isolation boundary ever hands out root.

## Decisions

- Operator decisions 2026-12-14: 87928e639c6d64e8 (SSH into the instance with sudo, only as an Ansible setting, default not root), 81a0bbd3cb56a5bb (the unprivileged Incus container stays the boundary, safety net N1 to N4), 5dd7135882ca2af7 (three levels and a boundary guard).
- `applications.web-app-hermes.services.hermes.terminal.mode` takes `sandbox` (default), `user` or `root`:
  - `sandbox`: today's behaviour; the terminal runs inside the Hermes container under the sandbox runtime and cannot reach the instance.
  - `user`: the deploy creates the user `hermes` in the instance, generates an SSH key pair, keeps the private key on the Hermes volume (0600) and in the KeePassXC vault of [152](152-hermes-agent-vault-in-nextcloud.md), and switches the Hermes terminal backend to SSH as that user.
  - `root`: as `user`, plus `hermes ALL=(ALL) NOPASSWD: ALL` in `/etc/sudoers.d/hermes`, validated with `visudo -cf`.
- Boundary guard: the deploy refuses `root` unless the target is a container or VM (`ansible_virtualization_role == 'guest'` and `ansible_virtualization_type` one of `lxc`, `kvm`); the refusal names the mode and the detected type. The type check alone admits any such guest; N1 binds `root` to an instance of `svc-virt-incus`, because the deploy asserts the snapshot certificate only `svc-virt-incus` pushes into its instances and takes a snapshot through it before the account or the sudo right exists.
- Switching down (`root` to `user` or `sandbox`) removes `/etc/sudoers.d/hermes` whatever it holds and the retention rule of the sudo I/O log; `sandbox` also removes the account the role created (recognised by its comment, not by a file in its home) with its home, the local directory and the key. Switching down removes the rights the role granted; anything the agent set up itself while root is undone by restoring an N1 snapshot.
- Safety net, on whenever the mode is `user` or `root`; the deploy refuses either mode without `snapshot.api` and `snapshot.server_certificate` unless `snapshot.required` is `false` (operator decision 2026-12-14 176acc30698a1f49: root may go live on an Incus host that cannot issue the snapshot certificate yet, N1 follows later; until then there is no restore point):
  - N1: an Incus snapshot of the instance daily and before every deploy, seven kept, with a documented one-command rollback; the snapshot client trusts only the pinned Incus server certificate and alerts on every failure;
  - N2: sudo I/O logging, kept `terminal.sudo_log_retention_days` (30) days, shipped to the Incus host outside Hermes' reach;
  - N3: the deploy stays authoritative; Hermes keeps its own changes under `/srv/hermes-local` or proposes them in the walle pull request;
  - N4: the instance's CPU, memory and disk limits stay as declared.
- No confirmation for root commands; N1 covers rollback.

## Out of Scope

- Turning the instance into a VM (later, if a kernel boundary is required).
- Root for Hermes on hosts outside Incus.

## Approach

```mermaid
flowchart TD
    M{terminal.mode} -->|sandbox| S[terminal in the gVisor container]
    M -->|user| U[user hermes + SSH key, terminal over SSH]
    M -->|root| G{Incus guest?}
    G -->|no| F[deploy fails with the detected type]
    G -->|yes| R[user + NOPASSWD sudo]
    U --> N[N1 snapshots, N2 sudo log, N3 deploy authoritative, N4 limits]
    R --> N
```

## Acceptance Criteria

- [ ] With no setting, the rendered Hermes configuration, the instance users and sudoers are unchanged from today.
- [ ] `user` creates `hermes` with an SSH key and no sudo; Hermes runs `id` over its terminal and gets `hermes`.
- [ ] `root` on an Incus container adds the validated sudoers file; Hermes runs `sudo -n true` successfully.
- [ ] `root` on a host that is not an Incus guest fails the deploy before any change.
- [ ] Switching from `root` to `sandbox` removes the sudoers file, the sudo log retention rule, the key and the account with its home.
- [ ] With `user` or `root` and `snapshot.required` left on, a snapshot exists before the deploy, the daily snapshot timer is active, and sudo logs reach the Incus host.
- [ ] The README of web-app-hermes documents the three modes, the guard, the safety net and the rollback command.

## Tests

- [ ] Unit tests of the mode validation and the guard over fixture facts (lxc guest, kvm guest, bare host), with the bare host as the negative control, and of the snapshot settings `user` and `root` require.
- [ ] Rendering tests of the Hermes terminal configuration for each mode.
- [ ] A lint that the sudoers template is only rendered when the mode is `root`.
