"""Render the remote MCP servers of a workstation into its coding agents.

Inputs:
    Deployment stdin: servers (each with name, url and bearer), targets
        (claude, codex, cursor and pi as booleans) and call_command, the
        absolute path of the MCP call helper the Pi skills run.
Outputs:
    CHANGED or UNCHANGED on stdout. No output carries a bearer.
"""

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
NAME_LIMIT = 60
BEARER = re.compile(r"[A-Za-z0-9._~+/-]+=*")
AGENTS = ("claude", "codex", "cursor", "pi")

STATE = Path(".config/infinito/mcp-remote.json")
CREDENTIALS = Path(".config/infinito/mcp-remote")
CODEX_ENV = Path(".codex/.env")
CURSOR = Path(".cursor/mcp.json")
PI_SKILLS = Path(".pi/agent/skills")

SKILL = """---
name: {skill}
description: {description}
---

# {name}

`{command}` reaches the remote MCP server `{name}` over streamable HTTP and reads its address and credential from a private file.

List the tools with their input schemas:

```bash
{command} {credential} list
```

Call one tool with a JSON object of arguments that matches its input schema:

```bash
{command} {credential} call <tool> '{{"argument": "value"}}'
```

Both commands print the server's JSON result. A tool error exits with status 1 and still prints the result.
"""


def write_private(path, content):
    """Write a file only its owner can read, atomically.

    Args:
        path: target file.
        content: text to write.

    Returns:
        True when the content or the mode changed.
    """
    if path.exists() and path.read_text() == content:
        changed = path.stat().st_mode & 0o777 != 0o600
        path.chmod(0o600)
        return changed
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    descriptor, temporary = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(descriptor, "w") as stream:
            stream.write(content)
        Path(temporary).replace(path)
    finally:
        Path(temporary).unlink(missing_ok=True)
    return True


def validate(servers):
    """Reject server entries the agents cannot carry safely.

    Args:
        servers: list of mappings with name, url and bearer.

    Returns:
        The same list, once every entry passed.
    """
    names = set()
    for server in servers:
        name = server["name"]
        if not NAME.fullmatch(name) or len(name) > NAME_LIMIT:
            raise ValueError(
                f"MCP server name {name!r} must be lowercase letters and digits "
                f"joined by single hyphens, at most {NAME_LIMIT} characters"
            )
        if name in names:
            raise ValueError(f"MCP server {name} is listed twice")
        url = urlsplit(server["url"])
        if (
            url.scheme not in ("http", "https")
            or not url.hostname
            or url.username
            or url.password
        ):
            raise ValueError(
                f"MCP server {name} needs an absolute HTTP(S) URL without credentials"
            )
        if not BEARER.fullmatch(server["bearer"]):
            raise ValueError(f"MCP server {name} needs an RFC 6750 bearer token")
        names.add(name)
    return servers


def env_name(name):
    prefix = "INFINITO_MCP_"  # nocheck: per-server agent env name, no repo key
    return prefix + name.upper().replace("-", "_") + "_BEARER"


def fingerprint(server):
    return hashlib.sha256(
        json.dumps([server["url"], server["bearer"]]).encode()
    ).hexdigest()


def run(argv):
    return subprocess.run(argv, capture_output=True, text=True, check=False)


def execute(runner, argv, name):
    if runner(argv).returncode != 0:
        raise RuntimeError(f"{argv[0]} mcp {argv[2]} failed for MCP server {name}")


def claude_get(name):
    return ["claude", "mcp", "get", name]


def claude_remove(name):
    return ["claude", "mcp", "remove", "--scope", "user", name]


def claude_add(server):
    return [
        "claude",
        "mcp",
        "add",
        "--transport",
        "http",
        "--scope",
        "user",
        server["name"],
        server["url"],
        "--header",
        f"Authorization: Bearer {server['bearer']}",
    ]


def apply_claude(runner, servers, stale, recorded):
    """Register the servers with Claude Code at user scope.

    Args:
        runner: callable taking an argv list, returning a CompletedProcess.
        servers: validated server entries.
        stale: names this role registered before and no longer lists.
        recorded: fingerprints of the registrations of the previous run.

    Returns:
        Tuple of the changed flag and the fingerprints now registered.
    """
    changed = False
    for name in stale:
        if runner(claude_get(name)).returncode == 0:
            execute(runner, claude_remove(name), name)
            changed = True
    registered = {}
    for server in servers:
        name = server["name"]
        registered[name] = fingerprint(server)
        present = runner(claude_get(name)).returncode == 0
        if present and recorded.get(name) == registered[name]:
            continue
        if present:
            execute(runner, claude_remove(name), name)
        execute(runner, claude_add(server), name)
        changed = True
    return changed, registered


def codex_get(name):
    return ["codex", "mcp", "get", name, "--json"]


def codex_remove(name):
    return ["codex", "mcp", "remove", name]


def codex_add(server):
    return [
        "codex",
        "mcp",
        "add",
        server["name"],
        "--url",
        server["url"],
        "--bearer-token-env-var",
        env_name(server["name"]),
    ]


def codex_matches(result, server):
    """Tell whether Codex already carries the server as rendered.

    Args:
        result: CompletedProcess of ``codex mcp get <name> --json``.
        server: validated server entry.

    Returns:
        True when the entry is enabled and points at the server's URL and
        bearer variable without extra headers.
    """
    if result.returncode != 0:
        return False
    current = json.loads(result.stdout)
    transport = current["transport"]
    return (
        current["enabled"] is True
        and transport["type"] == "streamable_http"
        and transport["url"] == server["url"]
        and transport["bearer_token_env_var"] == env_name(server["name"])
        and not transport.get("http_headers")
        and not transport.get("env_http_headers")
    )


def dotenv_content(text, servers, stale):
    """Merge the bearer variables into the text of Codex's ``.env``.

    Args:
        text: current file content, empty when the file is missing.
        servers: validated server entries.
        stale: names this role registered before and no longer lists.

    Returns:
        The new content; foreign variables keep their lines.
    """
    owned = {env_name(name) for name in stale} | {
        env_name(server["name"]) for server in servers
    }
    kept = [
        line
        for line in text.splitlines()
        if line.removeprefix("export ").split("=", 1)[0].strip() not in owned
    ]
    rendered = [f"{env_name(server['name'])}={server['bearer']}" for server in servers]
    return "".join(f"{line}\n" for line in kept + rendered)


def apply_codex(runner, home, servers, stale):
    """Register the servers with Codex and provide their bearer variables.

    Args:
        runner: callable taking an argv list, returning a CompletedProcess.
        home: home directory of the workstation user.
        servers: validated server entries.
        stale: names this role registered before and no longer lists.

    Returns:
        True when Codex's configuration or its ``.env`` changed.
    """
    changed = False
    for name in stale:
        if runner(codex_get(name)).returncode == 0:
            execute(runner, codex_remove(name), name)
            changed = True
    for server in servers:
        current = runner(codex_get(server["name"]))
        if codex_matches(current, server):
            continue
        if current.returncode == 0:
            execute(runner, codex_remove(server["name"]), server["name"])
        execute(runner, codex_add(server), server["name"])
        changed = True
    path = home / CODEX_ENV
    text = path.read_text() if path.exists() else ""
    content = dotenv_content(text, servers, stale)
    if not path.exists() and not content:
        return changed
    return write_private(path, content) or changed


def cursor_document(document, servers, stale):
    """Merge the servers into Cursor's ``mcp.json`` document.

    Args:
        document: parsed current file, empty when the file is missing.
        servers: validated server entries.
        stale: names this role registered before and no longer lists.

    Returns:
        A new document; foreign servers and keys stay as they are.
    """
    entries = dict(document.get("mcpServers", {}))
    for name in stale:
        entries.pop(name, None)
    for server in servers:
        entries[server["name"]] = {
            "url": server["url"],
            "headers": {"Authorization": f"Bearer {server['bearer']}"},
        }
    return {**document, "mcpServers": entries}


def apply_cursor(home, servers, stale):
    path = home / CURSOR
    document = json.loads(path.read_text()) if path.exists() else {}
    merged = cursor_document(document, servers, stale)
    if not servers and merged["mcpServers"] == document.get("mcpServers", {}):
        return False
    return write_private(path, json.dumps(merged, indent=2) + "\n")


def skill_document(home, server, call_command):
    description = (
        f"Use the tools of the remote MCP server {server['name']} at "
        f"{server['url']}. Load when a task needs {server['name']} or one of its tools."
    )
    return SKILL.format(
        skill=f"mcp-{server['name']}",
        description=json.dumps(description),
        name=server["name"],
        command=call_command,
        credential=home / CREDENTIALS / f"{server['name']}.json",
    )


def apply_pi(home, servers, stale, call_command):
    """Give Pi one skill per server and the credential its helper reads.

    Args:
        home: home directory of the workstation user.
        servers: validated server entries.
        stale: names this role registered before and no longer lists.
        call_command: absolute path of the MCP call helper.

    Returns:
        True when a skill or a credential file changed.
    """
    changed = False
    for name in stale:
        folder = home / PI_SKILLS / f"mcp-{name}"
        for path in (folder / "SKILL.md", home / CREDENTIALS / f"{name}.json"):
            if path.exists():
                path.unlink()
                changed = True
        if folder.is_dir() and not any(folder.iterdir()):
            folder.rmdir()
    for server in servers:
        credential = json.dumps(
            {"url": server["url"], "bearer": server["bearer"]}, indent=2
        )
        changed = (
            write_private(
                home / CREDENTIALS / f"{server['name']}.json", credential + "\n"
            )
            or changed
        )
        changed = (
            write_private(
                home / PI_SKILLS / f"mcp-{server['name']}" / "SKILL.md",
                skill_document(home, server, call_command),
            )
            or changed
        )
    return changed


def read_state(home):
    path = home / STATE
    if not path.exists():
        return {"servers": [], "claude": {}}
    return json.loads(path.read_text())


def configure(home, payload, runner):
    """Bring every targeted agent in line with the listed servers.

    Args:
        home: home directory of the workstation user.
        payload: deployment mapping of servers, targets and call_command.
        runner: callable taking an argv list, returning a CompletedProcess.

    Returns:
        True when any agent configuration or the ownership record changed.
    """
    servers = validate(payload["servers"])
    targets = payload["targets"]
    if any(type(targets[agent]) is not bool for agent in AGENTS):
        raise ValueError("targets must map claude, codex, cursor and pi to booleans")
    names = [server["name"] for server in servers]
    state = read_state(home)
    stale = sorted(set(state["servers"]) - set(names))
    claude = {name: digest for name, digest in state["claude"].items() if name in names}
    changed = False
    if targets["claude"]:
        claude_changed, claude = apply_claude(runner, servers, stale, claude)
        changed = claude_changed or changed
    if targets["codex"]:
        changed = apply_codex(runner, home, servers, stale) or changed
    if targets["cursor"]:
        changed = apply_cursor(home, servers, stale) or changed
    if targets["pi"]:
        changed = apply_pi(home, servers, stale, payload["call_command"]) or changed
    record = json.dumps({"servers": names, "claude": claude}, indent=2) + "\n"
    return write_private(home / STATE, record) or changed


def main():
    try:
        changed = configure(Path.home(), json.load(sys.stdin), run)
    except (ValueError, KeyError, TypeError, OSError, RuntimeError) as error:
        sys.exit(f"Remote MCP configuration failed: {error}")
    print("CHANGED" if changed else "UNCHANGED")


if __name__ == "__main__":
    main()
