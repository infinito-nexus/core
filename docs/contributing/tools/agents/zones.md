# Agent Zones 🗺️

Agent work runs in four places. This page states, for each one, what runs there and what it may reach. The rule catalog lives in [settings.md](claude/settings.md), the sandbox mechanics in [sandbox.md](claude/sandbox.md), and the trust argument in [security.md](claude/security.md).

| Zone | What runs there | Reads | Writes | Network | Credentials | Rule |
|---|---|---|---|---|---|---|
| 🏖️ Sandboxed Bash | Every Bash command an agent starts | Everything except `sandbox.filesystem.denyRead` | `sandbox.filesystem.allowWrite` of the project and user settings, nothing else | `sandbox.network.allowedDomains` through the filtering proxy; every Unix socket | Keys loaded into the SSH agent (never the key files); a read-only GitHub token when the host provides one | `deny` blocks, `ask` pauses, no `dangerouslyDisableSandbox` |
| 🧑‍💻 Host, operator | Commands the operator runs outside the agent: pushes, signed commits, `sudo`, user systemd units | Everything the operator can read | Everything the operator can write | Unrestricted | The operator's own: GPG, SSH, write-scoped `gh` | Agents hand these steps over as text; free text never passes through a shell; a script the sandbox can change runs only on the bytes the operator reviewed (sha256 pin) |
| 🐳 Containers | The compose stack and its Docker-in-Docker (`make compose-*`) | What the stack mounts, the repository at `/opt/src/infinito` | The stack's volumes | The stack's networks | The stack's generated test credentials | Reached only through `make` targets, never `docker exec`; see the accepted risk below |
| 🐙 GitHub | Actions runs, Apps, repository settings | Repository content and CI logs | Only through the operator: pushes, pull requests, merges, settings | GitHub's own | Actions secrets stay in GitHub and never reach an agent path | Agents read; every write is an operator step |

## Accepted Risk: The Docker Socket Is Host Root 🔓

Sandboxed Bash may connect to every Unix socket, so it reaches `/var/run/docker.sock`, and a container started through it can mount `/` as root. Docker-in-Docker also bypasses the `ask` rules on `docker run`. This is accepted while the host runs test workloads only ([security.md](claude/security.md#assumption-3-the-host-runs-only-test-workloads-), Assumptions 3, 5 and 6). A virtual machine per agent, with its own Docker daemon, closes it.
