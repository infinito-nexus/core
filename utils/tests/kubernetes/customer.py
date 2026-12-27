"""Reach the lab cluster the way a customer's deploy does.

A host outside the cluster deploys with the small account of
``docs/administration/kubernetes.md``. The check has to name what is missing
each time the administrator of the cluster takes one thing away.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import dump_yaml, dump_yaml_str, load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_SERVICES
from utils.tests.swarm.extend_inventory import DOCKER_VARS
from utils.tests.swarm.shape import TOPOLOGY_KEY, node_addresses

if TYPE_CHECKING:
    from collections.abc import Mapping

ACCOUNT = "infinito-deploy"
CHECK_NAMESPACE = "infinito-check"
CLUSTER_GROUPS = ("svc-k3s-member", "svc-k3s-server")
FIREWALL_TABLE = "infinito_svc_k3s_member"
NAMESPACES_FILE = (
    load_yaml_any(str(PROJECT_ROOT / "roles/svc-k8s-api" / ROLE_FILE_META_SERVICES))[
        "k8s-api"
    ]["access_dir"]
    + "/namespaces.yaml"
)
PLAYBOOK = "playbook-lab-customer.yml"
RIGHTS = PROJECT_ROOT / "roles/svc-k8s-api/files/rights.yaml"
VALUES = {
    "KUBERNETES_STORAGE_CLASSES": {"replicated": "local-path"},
    "MASK_CREDENTIALS_IN_LOGS": True,
    "NETWORK_CONTAINER_BRIDGE_RESOLVER": False,
    "NETWORK_KUBERNETES_ENCRYPTED": True,
    "NETWORK_KUBERNETES_POD_CIDR": "10.42.0.0/16",
    "NETWORK_KUBERNETES_SERVICE_CIDR": "10.43.0.0/16",
}


@dataclass(frozen=True)
class Taken:
    """One thing that is taken away before a check.

    Args:
        name: what it is.
        expected: how the line of the check begins that has to name it.
        values: the variables the inventory gives another value.
        blocks: the object the administrator adds, removed again afterwards.
        command: the ``kubectl`` arguments the administrator calls instead.
    """

    name: str
    expected: str
    values: dict[str, Any] = field(default_factory=dict)
    blocks: dict[str, Any] | None = None
    command: tuple[str, ...] = ()


def everything_taken(app_id: str) -> tuple[Taken, ...]:
    """
    Args:
        app_id: the app whose namespace the administrator prepared.
    """
    named = {"name": "lab-proof", "namespace": CHECK_NAMESPACE}
    return (
        Taken(
            "version",
            "version: the cluster runs v",
            values={"K8S_API_MINIMUM_VERSION": "99.0"},
        ),
        Taken(
            "storage class",
            "storage: KUBERNETES_STORAGE_CLASSES names the class 'gone' for "
            "replicated volumes, which does not exist",
            values={"KUBERNETES_STORAGE_CLASSES": {"replicated": "gone"}},
        ),
        Taken(
            "network policies",
            "network policies: a pod still reaches a port that a policy closes",
            blocks={
                "apiVersion": "networking.k8s.io/v1",
                "kind": "NetworkPolicy",
                "metadata": named,
                "spec": {
                    "podSelector": {},
                    "policyTypes": ["Ingress", "Egress"],
                    "ingress": [{}],
                    "egress": [{}],
                },
            },
        ),
        Taken(
            "way in",
            "way in from outside: ",
            blocks={
                "apiVersion": "v1",
                "kind": "ResourceQuota",
                "metadata": named,
                "spec": {"hard": {"services.loadbalancers": "0"}},
            },
        ),
        Taken(
            "rights",
            f"rights: in the namespace '{CHECK_NAMESPACE}' the deploy account may "
            "not create pods",
            command=(
                "delete",
                "rolebinding",
                CHECK_NAMESPACE,
                "--namespace",
                CHECK_NAMESPACE,
            ),
        ),
        Taken(
            "level",
            f"labels: the namespace '{app_id}' needs "
            "pod-security.kubernetes.io/enforce=restricted (it has privileged)",
            command=(
                "label",
                "namespace",
                app_id,
                "pod-security.kubernetes.io/enforce=privileged",
                "--overwrite",
            ),
        ),
    )


def on(node: str, *argv: str, given: str = "") -> str:
    """
    Args:
        node: a node of the lab.
        argv: the command that runs there.
        given: its input.

    Returns:
        Its output.
    """
    done = subprocess.run(
        ["docker", "exec", "-i", node, *argv],
        input=given,
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode:
        raise SystemExit(
            f"kubernetes-customer: {argv[0]} {argv[1]} failed on {node}: {done.stderr}"
        )
    return done.stdout


def access_file(server: str, authority: str, token: str) -> str:
    """
    Args:
        server: address of the API.
        authority: its certificate authority in base64.
        token: the token of the deploy account.

    Returns:
        The access file of the guide.
    """
    cluster = {"server": server, "certificate-authority-data": authority}
    context = {"cluster": "customer", "user": ACCOUNT}
    return dump_yaml_str(
        {
            "apiVersion": "v1",
            "kind": "Config",
            "clusters": [{"name": "customer", "cluster": cluster}],
            "users": [{"name": ACCOUNT, "user": {"token": token}}],
            "contexts": [{"name": "customer", "context": context}],
            "current-context": "customer",
        }
    )


def open_account(env: Mapping[str, str]) -> str:
    """Create the account of the guide and let its host reach the API.

    Args:
        env: environment carrying the lab topology.

    Returns:
        The access file of the account.
    """
    admin = env["MGR"]
    on(admin, "kubectl", "apply", "-f", "-", given=read_text(str(RIGHTS)))
    on(
        admin,
        *("nft", "add", "element", "inet", FIREWALL_TABLE, "peers_ipv4"),
        f"{{ {env['BACKUP_IP']} }}",
    )
    token = on(
        admin,
        *("kubectl", "create", "token", ACCOUNT, "--namespace", ACCOUNT),
        "--duration=3h",
    )
    authority = on(
        admin,
        *("kubectl", "config", "view", "--raw", "--output"),
        "jsonpath={.clusters[0].cluster.certificate-authority-data}",
    )
    return access_file(f"https://{env['MGR_IP']}:6443", authority, token.strip())


def write_inventory(inv_dir: str, access: str, env: Mapping[str, str]) -> str:
    """Write the inventory of a customer beside the one of the lab.

    Args:
        inv_dir: inventory directory of the round.
        access: the access file of the deploy account.
        env: environment carrying the lab topology.

    Returns:
        The directory of the new inventory. Its only host is no part of the
        cluster, runs no name service and deploys every app of the round.
    """
    host = env["BACKUP_NODE"]
    target = Path(f"{inv_dir}-customer")
    shutil.copytree(inv_dir, target, dirs_exist_ok=True)
    devices = target / "devices.yml"
    groups = {*load_yaml_any(str(devices))["all"]["children"], "svc-k8s-api"}
    children = {
        group: {"hosts": {host: dict(DOCKER_VARS)}}
        for group in sorted(groups - {*CLUSTER_GROUPS})
    }
    dump_yaml(str(devices), {"all": {"children": children}})
    lab = load_yaml_any(str(target / "host_vars" / f"{env['MGR']}.yml"))
    internet = lab.get("networks", {}).get("internet", {})
    credentials = {"secrets": {"credentials": {"access_file": access}}}
    variables = {
        **lab,
        **VALUES,
        "NETWORK_KUBERNETES_CLOSED_CIDRS": [
            VALUES["NETWORK_KUBERNETES_POD_CIDR"],
            VALUES["NETWORK_KUBERNETES_SERVICE_CIDR"],
            *sorted(
                f"{address}/32"
                for address in node_addresses(env, env[TOPOLOGY_KEY]).values()
            ),
        ],
        "networks": {"internet": {**internet, "ip4": env["BACKUP_IP"], "dns": ""}},
        "applications": {**lab.get("applications", {}), "svc-k8s-api": credentials},
    }
    path = target / "host_vars" / f"{host}.yml"
    path.touch(mode=0o600)
    dump_yaml(str(path), variables)
    return str(target)


def check(folder: str, values: Mapping[str, Any]) -> tuple[int, str]:
    """
    Args:
        folder: directory of the customer's inventory.
        values: variables that count more than those of the inventory.

    Returns:
        The exit status of ``svc-k8s-api`` and its output on one line, without
        the quoting of YAML.
    """
    done = subprocess.run(
        [
            "ansible-playbook",
            "-i",
            f"{folder}/devices.yml",
            "--vault-password-file",
            f"{folder}/.password",
            "-e",
            json.dumps({"MASK_CREDENTIALS_IN_LOGS": True, **values}),
            PLAYBOOK,
        ],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    print(done.stdout, done.stderr, flush=True)
    return done.returncode, " ".join(done.stdout.replace("''", "'").split())


def expect(folder: str, topic: str, expected: str, values: Mapping[str, Any]) -> None:
    """Run the check and stop unless it does what is expected.

    Args:
        folder: directory of the customer's inventory.
        topic: what was taken away.
        expected: the text that names it, empty when nothing is missing.
        values: as for ``check``.
    """
    started = time.monotonic()
    code, said = check(folder, values)
    seconds = round(time.monotonic() - started)
    if expected and (not code or expected not in said):
        raise SystemExit(
            f"kubernetes-customer: without {topic} the check did not say {expected!r}"
        )
    if code and not expected:
        raise SystemExit(f"kubernetes-customer: the check refused a cluster {topic}")
    print(
        f"=== kubernetes-customer: {topic}: {expected or 'accepted'} ({seconds} s) ===",
        flush=True,
    )


def prove(app_id: str, inv_dir: str) -> str:
    """Follow the guide up to its first deploy, then take one thing after the other.

    Args:
        app_id: the app the customer deploys.
        inv_dir: inventory directory of the round.

    Returns:
        The directory of the customer's inventory, which is ready for the deploy.
    """
    env = os.environ
    admin, host = env["MGR"], env["BACKUP_NODE"]
    on(admin, "kubectl", "delete", "namespace", app_id, "--ignore-not-found")
    folder = write_inventory(inv_dir, open_account(env), env)

    expect(
        folder,
        "the namespace of the app",
        f"namespace: '{app_id}' does not exist, or the deploy account holds no right "
        "in it; apply namespaces.yaml",
        {},
    )
    prepared = on(host, "cat", NAMESPACES_FILE)
    ready = read_text(str(RIGHTS)) + "---\n" + prepared
    on(admin, "kubectl", "apply", "-f", "-", given=ready)
    expect(folder, "with everything of the guide", "", {})

    for taken in everything_taken(app_id):
        if taken.blocks:
            blocked = json.dumps(taken.blocks)
            on(admin, "kubectl", "apply", "-f", "-", given=blocked)
        elif taken.command:
            on(admin, "kubectl", *taken.command)
        expect(folder, taken.name, taken.expected, taken.values)
        if taken.blocks:
            on(admin, "kubectl", "delete", "-f", "-", given=blocked)
        on(admin, "kubectl", "apply", "-f", "-", given=ready)
    return folder
