from __future__ import annotations

import json
import shutil
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519

from tests.utils.openbao_stub import OpenBaoStub

from ._semaphore_fake import SCRIPTS_DIR, WORKSPACE_ID

COMMIT = "0123456789abcdef0123456789abcdef01234567"
HOST = "203.0.113.10"
HOST_KEY = (
    "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIJ2bWvH4yR8xq3k6m0sT9cUeLwPzA1nB5dF7gK2hQ4jX"
)
SHIM = """#!/usr/bin/env python3
import json, os, re, subprocess, sys
from pathlib import Path
name = Path(sys.argv[0]).name
args = sys.argv[1:]
if name == "ansible-inventory":
    print(os.environ.get("SHIM_HOST_VARS", "{}"))
    sys.exit(0)
if name == "git":
    with open(os.environ["SHIM_GIT_RECORD"], "a") as record:
        record.write(json.dumps(args) + "\\n")
    if args[:1] == ["rev-parse"]:
        print(os.environ["SHIM_HEAD"])
    sys.exit(0)
ssh = os.environ.get("ANSIBLE_SSH_ARGS", "")
known = re.search(r"UserKnownHostsFile=(\\S+)", ssh)
control = re.search(r"ControlPath=(\\S+)/cp-%C", ssh)
extra = [a[1:] for a in args if a.startswith("@")]
operation = json.loads(Path(extra[0]).read_text()) if extra else None
agent = os.environ.get("SSH_AUTH_SOCK", "")
listed = subprocess.run(["ssh-add", "-L"], capture_output=True, text=True) if agent else None
key_file = args[args.index("--private-key") + 1] if "--private-key" in args else None
with open(os.environ["SHIM_RECORD"], "a") as record:
    record.write(json.dumps({
        "name": name,
        "argv": args,
        "cwd": os.getcwd(),
        "operation": operation,
        "ssh": ssh,
        "known_hosts": Path(known.group(1)).read_text() if known else None,
        "workdir": control.group(1) if control else None,
        "workdir_exists": bool(control) and Path(control.group(1)).is_dir(),
        "agent_socket": agent,
        "agent_pid": os.environ.get("SSH_AGENT_PID", ""),
        "agent_keys": listed.stdout.splitlines() if listed and listed.returncode == 0 else [],
        "private_key": Path(key_file).read_text() if key_file else None,
    }) + "\\n")
if "-t" in args:
    result = json.loads(os.environ.get("SHIM_RESULTS", "{}")).get(args[args.index("-m") + 1])
    if result is not None:
        tree = Path(args[args.index("-t") + 1])
        tree.mkdir(parents=True, exist_ok=True)
        (tree / args[0]).write_text(json.dumps(result))
"""
HELPERS = (
    "roles/web-app-semaphore/files/python/workspace_ssh_key.py",
    "roles/web-app-semaphore/files/python/lockout_guard.py",
    "roles/web-app-semaphore/files/python/release_host.py",
    "roles/web-app-semaphore/files/python/proof_of_release.py",
    "roles/web-app-semaphore/files/python/transport_guard.py",
    "roles/web-app-semaphore/files/python/inventory_guard.py",
)
PERMIT_KEYS = "prohibit-password"
BAO_ROLE = f"ws-{WORKSPACE_ID}"
TASK_JWT = "task-jwt-of-the-task"
BAO_TOKEN = "bao-token-of-the-task"
KEY_PATH = f"ws-{WORKSPACE_ID}/ssh"
REFERENCE = {"openbao": f"tenant/{KEY_PATH}#private_key"}
AGENT_GONE_SECONDS = 5
KILL_LINE = '\t\tkill "${TASK_AGENT_PID}" 2>/dev/null || stopped=$?\n'
GUARD_CALL = 'python3 -I "${helpers}/lockout_guard.py"'
TRANSPORT_CALL = 'python3 -I "${helpers}/transport_guard.py"'
INVENTORY_GUARD_CALL = 'python3 -I "${helpers}/lockout_guard.py" "${DEPLOY_LOGIN}"'
# Exception: a stand-in that exits without reading its stdin (true) lets
# printf die of SIGPIPE under host.sh's pipefail, so the guard refuses after
# all, under load.
DRAIN = "cat >/dev/null"


def key_pair():
    """Returns:
    A fresh OpenSSH private key and its public line without comment.
    """
    key = ed25519.Ed25519PrivateKey.generate()
    private = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.OpenSSH,
        serialization.NoEncryption(),
    ).decode()
    public = (
        key.public_key()
        .public_bytes(
            serialization.Encoding.OpenSSH, serialization.PublicFormat.OpenSSH
        )
        .decode()
    )
    return private, public


def host_vars(reference, public, permit=PERMIT_KEYS):
    """Args:
    reference: the value of ``WORKSPACE_SSH_KEY``.
    public: the public key line ``users.root.authorized_keys`` holds, None
        for an empty list.
    permit: ``SYS_SVC_SSHD_PERMIT_ROOT_LOGIN``, None to leave the role
        default in force.

    Returns:
        The host variables ``ansible-inventory --host`` prints, as JSON.
    """
    variables = {
        "ansible_user": "root",
        "WORKSPACE_SSH_KEY": reference,
        "users": {"root": {"authorized_keys": [public] if public else []}},
    }
    if permit is not None:
        variables["SYS_SVC_SSHD_PERMIT_ROOT_LOGIN"] = permit
    return json.dumps(variables)


def openbao_login(case, secrets):
    """Args:
    case: the running test case; the OpenBao stub closes with it.
    secrets: ``{<mount>/<path>: data}`` the stub holds.

    Returns:
        The workspace and its OpenBao login, the environment of a task that
        may read the tenant secrets of its workspace.
    """
    bao = OpenBaoStub(
        {BAO_TOKEN: [f"tenant/ws-{WORKSPACE_ID}/"]},
        {(BAO_ROLE, TASK_JWT): BAO_TOKEN},
    )
    case.addCleanup(bao.close)
    for path, data in secrets.items():
        bao.put(path, data)
    return {
        "WORKSPACE": WORKSPACE_ID,
        "BAO_ADDR": bao.addr,
        "BAO_CACERT": bao.cafile,
        "BAO_ROLE": BAO_ROLE,
        "SEMAPHORE_JWT": TASK_JWT,
    }


def workspace_login(case):
    """Args:
    case: the running test case; the OpenBao stub closes with it.

    Returns:
        ``(env, private_key, public_key)``: the workspace, its OpenBao login
        and the host variables of a task whose ``WORKSPACE_SSH_KEY`` names
        the key the stub holds at ``tenant/<KEY_PATH>``.
    """
    private, public = key_pair()
    env = openbao_login(case, {f"tenant/{KEY_PATH}": {"private_key": private}})
    return env | {"SHIM_HOST_VARS": host_vars(REFERENCE, public)}, private, public


def _planted(tmp, line, replacement, script="lib.sh"):
    planted = Path(tmp) / "planted"
    shutil.copytree(SCRIPTS_DIR, planted)
    lib = planted / script
    text = lib.read_text(encoding="utf-8")  # nocheck: cache-read tempdir
    if line not in text:
        raise AssertionError(f"{script} no longer holds {line.strip()}")
    lib.write_text(text.replace(line, replacement), encoding="utf-8")
    return planted


def planted_without_kill(tmp):
    """Args:
    tmp: a scratch directory.

    Returns:
        A copy of the scripts folder whose ``lib.sh`` never kills the task agent.
    """
    return _planted(tmp, KILL_LINE, "\t\t:\n")


def planted_without_guard(tmp):
    """Args:
    tmp: a scratch directory.

    Returns:
        A copy of the scripts folder whose ``lib.sh`` never runs the lock-out guard.
    """
    return _planted(tmp, GUARD_CALL, DRAIN)


def planted_without_inventory_guard(tmp):
    """Args:
    tmp: a scratch directory.

    Returns:
        A copy of the scripts folder whose ``deploy.sh`` never runs the
        lock-out guard over the inventory of an administrator deploy.
    """
    return _planted(tmp, INVENTORY_GUARD_CALL, DRAIN, script="deploy.sh")


def planted_without_transport_guard(tmp):
    """Args:
    tmp: a scratch directory.

    Returns:
        A copy of the scripts folder whose ``lib.sh`` never runs the transport guard.
    """
    return _planted(tmp, TRANSPORT_CALL, DRAIN)


def deploy_env(**overrides):
    """Args:
    overrides: variables to set; None drops one.

    Returns:
        The environment of a valid workspace deploy.
    """
    env = {
        "WORKSPACE": WORKSPACE_ID,
        "WORKSPACE_DNS_ZONE": "ws.example.org",
        "WORKSPACE_TARGETS": f"{HOST}:22",
        "SALES_ORDER": "SO-1001",
        "LINE": "1",
        "HOST": HOST,
        "HOST_KEY": HOST_KEY,
        "ROLES": "web-app-wiki",
        "DNS_LABEL": "wiki",
        "INVENTORY_COMMIT": COMMIT,
    }
    env.update(overrides)
    return {k: v for k, v in env.items() if v is not None}


def host_env(**overrides):
    """Args:
    overrides: variables to set; None drops one.

    Returns:
        The environment of a valid ``update`` or ``backup``.
    """
    env = {
        "WORKSPACE_TARGETS": f"{HOST}:22",
        "HOST": HOST,
        "HOST_KEY": HOST_KEY,
        "INVENTORY_COMMIT": COMMIT,
        "WORKSPACE_INVENTORY_FILE": "devices.yml",
    }
    env.update(overrides)
    return {k: v for k, v in env.items() if v is not None}
