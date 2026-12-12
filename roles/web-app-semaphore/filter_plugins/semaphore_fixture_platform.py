from __future__ import annotations

import base64
import re
from collections.abc import Iterable, Mapping
from fnmatch import fnmatchcase
from typing import Any

from ansible.errors import AnsibleFilterError

from utils.cache.yaml import dump_yaml_str, load_yaml_str
from utils.handler.vault import VaultScalar
from utils.networks.mesh import APPLICATION_ID as MESH_APPLICATION_ID
from utils.networks.mesh import INTERFACES_KEY as MESH_INTERFACES_KEY
from utils.templating.ansible import to_plain

APPLICATIONS_KEY = "applications"
USERS_KEY = "users"
USER_CREDENTIAL = "password"
SECRETS_KEY = "secrets"
CREDENTIALS_KEY = "credentials"
CONNECTION_PREFIX = "ansible_"
HOST_VARS_DIR = "host_vars"
REFERENCE_KEY = "openbao"
ENV_LOOKUP = re.compile(r"""lookup\(\s*['"]env['"]""")


def _load_mapping(text: str, what: str) -> Mapping:
    loaded = load_yaml_str(text)
    if loaded is None:
        return {}
    if not isinstance(loaded, Mapping):
        raise AnsibleFilterError(f"{what} is no YAML mapping")
    return loaded


def _without_credentials(application_id: str, config: Any) -> Any:
    if not isinstance(config, Mapping) or SECRETS_KEY not in config:
        return config
    secrets = config[SECRETS_KEY]
    if not isinstance(secrets, Mapping) or set(secrets) - {CREDENTIALS_KEY}:
        raise AnsibleFilterError(
            f"applications.{application_id}.{SECRETS_KEY} holds more than {CREDENTIALS_KEY}, which the fixture cannot reference"
        )
    return {key: value for key, value in config.items() if key != SECRETS_KEY}


def _without_password(user: Any) -> Any:
    if not isinstance(user, Mapping):
        return user
    return {key: value for key, value in user.items() if key != USER_CREDENTIAL}


def _merge(base: Any, overlay: Any) -> Any:
    if not isinstance(base, Mapping) or not isinstance(overlay, Mapping):
        return overlay
    merged = dict(base)
    for key, value in overlay.items():
        merged[key] = _merge(base[key], value) if key in base else value
    return merged


def _is_reference(value: Any) -> bool:
    return (
        isinstance(value, Mapping)
        and set(value) == {REFERENCE_KEY}
        and isinstance(value[REFERENCE_KEY], str)
    )


def _leaves(node: Any, path: str) -> list[tuple[str, Any]]:
    if _is_reference(node) or not isinstance(node, Mapping):
        return [(path, node)]
    return [
        leaf for key, value in node.items() for leaf in _leaves(value, f"{path}.{key}")
    ]


def _value_findings(built: Mapping) -> list[str]:
    findings = []
    for application_id, config in (built.get(APPLICATIONS_KEY) or {}).items():
        credentials = ((config or {}).get(SECRETS_KEY) or {}).get(CREDENTIALS_KEY) or {}
        prefix = f"applications.{application_id}.{SECRETS_KEY}.{CREDENTIALS_KEY}"
        findings += [
            path
            for path, value in _leaves(credentials, prefix)
            if not _is_reference(value)
        ]
    for name, user in (built.get(USERS_KEY) or {}).items():
        if (
            isinstance(user, Mapping)
            and USER_CREDENTIAL in user
            and not _is_reference(user[USER_CREDENTIAL])
        ):
            findings.append(f"users.{name}.{USER_CREDENTIAL}")
    return findings


def _vaulted(node: Any, path: str) -> list[str]:
    if isinstance(node, VaultScalar):
        return [path]
    if isinstance(node, Mapping):
        return [
            found
            for key, value in node.items()
            for found in _vaulted(value, f"{path}.{key}" if path else str(key))
        ]
    if isinstance(node, list):
        return [
            found
            for index, value in enumerate(node)
            for found in _vaulted(value, f"{path}[{index}]")
        ]
    return []


def _leaf_paths(node: Any, path: str) -> list[tuple[str, Any]]:
    if isinstance(node, Mapping):
        return [
            leaf
            for key, value in node.items()
            for leaf in _leaf_paths(value, f"{path}.{key}" if path else str(key))
        ]
    if isinstance(node, list):
        return [
            leaf
            for index, value in enumerate(node)
            for leaf in _leaf_paths(value, f"{path}[{index}]")
        ]
    return [(path, node)]


def _unclassified_env_reads(
    built: Mapping, pinned: Mapping[str, Any], unpinned: Iterable[str]
) -> list[str]:
    pinned_paths = {path for path, _ in _leaf_paths(pinned, "")}
    patterns = [str(pattern) for pattern in unpinned]
    return [
        path
        for path, value in _leaf_paths(built, "")
        if isinstance(value, str)
        and ENV_LOOKUP.search(value)
        and path not in pinned_paths
        and not any(fnmatchcase(path, pattern) for pattern in patterns)
    ]


def semaphore_fixture_host_vars(
    text: str,
    references: Mapping[str, Any],
    connection: Mapping[str, Any],
    pinned: Mapping[str, Any],
    unpinned: Iterable[str],
) -> str:
    """Args:
    text: the host_vars file of the platform host, as its inventory holds it.
    references: the OpenBao references of the platform credentials, shaped
        ``{users: {<name>: {password: ref}}, applications: {<id>: {secrets:
        {credentials: {<field>: ref}}}}}``.
    connection: the ``ansible_*`` variables the runner reaches that host with.
    pinned: platform variables as the platform deploy rendered them, for
        values ``text`` reads from the deploying controller's environment,
        which the runner does not have.
    unpinned: dotted path patterns (``fnmatch``) of the values reading that
        environment which the runner gets unresolved, every credential among
        them.

    Returns:
        The host_vars of the platform host in the fixture as YAML: the
        platform's own variables without any credential value or ``ansible_*``
        variable, overlaid with ``references``, ``pinned`` and ``connection``.
        A value reading the controller's environment that neither ``pinned``
        nor ``unpinned`` covers, a vaulted value or a credential that is no
        reference is refused, naming its path.
    """
    loaded = _load_mapping(text, "the host_vars of the platform host")
    built: dict[str, Any] = {}
    for key, value in loaded.items():
        if str(key).startswith(CONNECTION_PREFIX):
            continue
        if key == APPLICATIONS_KEY and isinstance(value, Mapping):
            built[key] = {
                app: _without_credentials(str(app), config)
                for app, config in value.items()
            }
        elif key == USERS_KEY and isinstance(value, Mapping):
            built[key] = {name: _without_password(user) for name, user in value.items()}
        else:
            built[key] = value
    unclassified = _unclassified_env_reads(built, to_plain(pinned), unpinned)
    if unclassified:
        raise AnsibleFilterError(
            "the host_vars of the platform host read the deploying controller's environment, "
            "which the runner lacks, without a pin or an unpinned entry: "
            + ", ".join(unclassified)
        )
    built = _merge(built, to_plain(references))
    built = _merge(built, to_plain(pinned))
    built.update(to_plain(connection))
    refused = sorted(_vaulted(built, "") + _value_findings(built))
    if refused:
        raise AnsibleFilterError(
            "the fixture host_vars of the platform host keep values that are no OpenBao reference: "
            + ", ".join(refused)
        )
    return dump_yaml_str(built)


def _without_mesh_interfaces(host_vars: dict[str, Any]) -> dict[str, Any]:
    applications = host_vars.get(APPLICATIONS_KEY)
    mesh = (
        applications.get(MESH_APPLICATION_ID)
        if isinstance(applications, Mapping)
        else None
    )
    networks = mesh.get("networks") if isinstance(mesh, Mapping) else None
    if not isinstance(networks, Mapping) or MESH_INTERFACES_KEY not in networks:
        return host_vars
    kept_networks = {k: v for k, v in networks.items() if k != MESH_INTERFACES_KEY}
    return {
        **host_vars,
        APPLICATIONS_KEY: {
            **applications,
            MESH_APPLICATION_ID: {**mesh, "networks": kept_networks},
        },
    }


def semaphore_fixture_node_host_vars(
    platform_host_vars: str, nodes: Iterable[str]
) -> list[dict[str, str]]:
    """Args:
    platform_host_vars: the host_vars of the platform host in the fixture, as
        ``semaphore_fixture_host_vars`` returns them.
    nodes: the Workspaces name of every platform node beside the stack host.

    Returns:
        One ``{path, content}`` entry per node, ``host_vars/<node>.yml``
        holding ``platform_host_vars`` without any ``ansible_*`` variable and
        without the mesh interfaces of the stack host
        (``applications.svc-net-wireguard.networks.interfaces``), so each
        node resolves the platform's variables as on the platform, where every
        node carries the host_vars of the stack host, keeps the connection the
        Workspaces inventory gives it and claims no mesh address of another
        node.
    """
    shared = {
        key: value
        for key, value in _load_mapping(
            platform_host_vars, "the host_vars of the platform host"
        ).items()
        if not str(key).startswith(CONNECTION_PREFIX)
    }
    content = dump_yaml_str(_without_mesh_interfaces(shared))
    return [
        {"path": f"{HOST_VARS_DIR}/{node}.yml", "content": content}
        for node in sorted(str(name) for name in to_plain(list(nodes)))
    ]


def _hosts(inventory: Mapping) -> set[str]:
    found: set[str] = set()
    pending = [inventory.get("all") or {}]
    while pending:
        group = pending.pop()
        if not isinstance(group, Mapping):
            continue
        found.update(str(name) for name in (group.get("hosts") or {}))
        pending.extend((group.get("children") or {}).values())
    return found


def semaphore_fixture_workspaces(
    text: str,
    nodes: Mapping[str, str],
    stack_host: str,
    node_groups: Iterable[str],
    connections: Mapping[str, Mapping],
) -> str:
    """Args:
    text: the inventory file of the platform deploy.
    nodes: the name the platform inventory gives each platform node, mapped
        to the name the fixture's Workspaces inventory gives it.
    stack_host: the platform node, by its platform name, whose host_vars
        file carries its connection and that alone runs the workspace roles.
    node_groups: the groups every other node of ``nodes`` joins, those that
        decide the deployment mode and the nodes a task delegates to.
    connections: the ``ansible_*`` variables the runner reaches a node with,
        by its Workspaces name, for each node beside ``stack_host``.

    Returns:
        The Workspaces inventory as YAML: ``stack_host`` in every group the
        platform inventory puts it in, every other node of ``nodes`` with its
        ``connections`` entry in those of ``node_groups`` the platform
        inventory puts it in, each under its Workspaces name. A node in no
        such group is refused.
    """
    root = _load_mapping(text, "the platform inventory").get("all") or {}
    children = (root.get("children") or {}) if isinstance(root, Mapping) else {}
    plain_nodes = {str(key): str(value) for key, value in to_plain(nodes).items()}
    plain_connections = to_plain(connections)
    shared = {str(group) for group in to_plain(list(node_groups))}
    stack = str(stack_host)
    groups: dict[str, dict[str, Any]] = {}
    grouped: set[str] = set()
    for name, group in sorted(children.items(), key=lambda item: str(item[0])):
        members = (group.get("hosts") or {}) if isinstance(group, Mapping) else {}
        joined = [
            str(member)
            for member in members
            if str(member) in plain_nodes
            and (str(member) == stack or str(name) in shared)
        ]
        if joined:
            groups[str(name)] = {
                "hosts": dict(
                    sorted(
                        (
                            plain_nodes[member],
                            dict(plain_connections.get(plain_nodes[member]) or {}),
                        )
                        for member in joined
                    )
                )
            }
            grouped.update(joined)
    ungrouped = sorted(set(plain_nodes) - grouped)
    if ungrouped:
        raise AnsibleFilterError(
            f"the platform inventory puts {', '.join(ungrouped)} in no group"
        )
    return dump_yaml_str({"all": {"children": groups}})


def semaphore_fixture_node_connections(
    nodes: Mapping[str, str], hostvars: Mapping[str, Any], stack_host: str
) -> dict[str, dict[str, str]]:
    """Args:
    nodes: as ``semaphore_fixture_workspaces`` takes it.
    hostvars: the hostvars of the platform deploy, facts gathered.
    stack_host: the platform node a host_vars file carries, left out.

    Returns:
        By Workspaces name, ``ansible_host`` (the node's default IPv4
        address) and ``ansible_connection: ssh`` of every other node. A node
        without a gathered default IPv4 address is refused.
    """
    connections: dict[str, dict[str, str]] = {}
    missing = []
    for node, name in to_plain(nodes).items():
        if str(node) == str(stack_host):
            continue
        facts = (hostvars.get(node) or {}).get("ansible_facts") or {}
        address = str((facts.get("default_ipv4") or {}).get("address") or "").strip()
        if not address:
            missing.append(str(node))
            continue
        connections[str(name)] = {"ansible_host": address, "ansible_connection": "ssh"}
    if missing:
        raise AnsibleFilterError(
            f"no default IPv4 address is gathered for {', '.join(sorted(missing))}, "
            "so the runner cannot reach it"
        )
    return connections


def semaphore_fixture_node_known_hosts(
    results: Iterable[Mapping[str, Any]], loop_var: str
) -> list[str]:
    """Args:
    results: the ``slurp`` results of the SSH host key file of each node,
        looped over the ``dict2items`` of ``semaphore_fixture_node_connections``.
    loop_var: the ``loop_var`` of that loop.

    Returns:
        One ``<ansible_host> <type> <base64>`` known_hosts line per node. A
        file that holds no ``<type> <base64>`` key is refused.
    """
    lines = []
    for result in results:
        node = result[loop_var]
        fields = base64.b64decode(str(result["content"])).decode().split()
        if len(fields) < 2:
            raise AnsibleFilterError(f"the SSH host key of {node['key']} holds no key")
        lines.append(f"{node['value']['ansible_host']} {fields[0]} {fields[1]}")
    return lines


def semaphore_fixture_inventory_findings(
    devices: str, workspaces: str, platform: Iterable[str], target: str
) -> list[str]:
    """Args:
    devices: the inventory of the ``deploy`` template, as committed.
    workspaces: the inventory of the Workspaces project, as committed.
    platform: the Workspaces names of the platform nodes of the fixture.
    target: the customer device of the fixture.

    Returns:
        One message per way the two inventories mix their hosts, empty when
        ``devices`` lists the target and no platform node and ``workspaces``
        lists the platform nodes alone.
    """
    device_hosts = _hosts(_load_mapping(devices, "devices.yml"))
    workspace_hosts = _hosts(_load_mapping(workspaces, "workspaces.yml"))
    platform_hosts = {str(host) for host in to_plain(list(platform))}
    findings = [
        f"devices.yml lists the platform host {host}, so every deploy would reach it"
        for host in sorted(platform_hosts & device_hosts)
    ]
    if target not in device_hosts:
        findings.append(f"devices.yml lists no {target}")
    if workspace_hosts != platform_hosts:
        findings.append(
            f"workspaces.yml lists {sorted(workspace_hosts)}, not the platform nodes {sorted(platform_hosts)} alone"
        )
    return findings


def _blob(public: str) -> tuple[str, ...]:
    return tuple(str(public).split()[:2])


def semaphore_fixture_key_findings(
    fixture: str, others: Mapping[str, str]
) -> list[str]:
    """Args:
    fixture: the public half of the fixture key.
    others: the public halves the fixture key has to differ from, by name.

    Returns:
        One message per named key the fixture key equals.
    """
    return [
        f"the fixture key equals the {name} key"
        for name, other in sorted(others.items())
        if _blob(other) == _blob(fixture)
    ]


class FilterModule:
    def filters(self):
        return {
            "semaphore_fixture_host_vars": semaphore_fixture_host_vars,
            "semaphore_fixture_inventory_findings": semaphore_fixture_inventory_findings,
            "semaphore_fixture_key_findings": semaphore_fixture_key_findings,
            "semaphore_fixture_node_connections": semaphore_fixture_node_connections,
            "semaphore_fixture_node_host_vars": semaphore_fixture_node_host_vars,
            "semaphore_fixture_node_known_hosts": semaphore_fixture_node_known_hosts,
            "semaphore_fixture_workspaces": semaphore_fixture_workspaces,
        }
