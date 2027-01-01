"""The rights role meta declares for a service, and the policy of an exception."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from typing import Any

from utils.kubernetes.cluster import ADMISSION_POLICY, NAMESPACE_LABEL
from utils.kubernetes.errors import RenderError
from utils.kubernetes.model import SERVICE_LABEL, Rights, is_dns_label
from utils.roles.applications.services.engines import ENGINES
from utils.roles.mapping import ROLE_FILE_META_SERVICES

LOGIN_PROXY = ("web-app-keycloak", "sso_proxy")
FOLDERS = ("writable", "filled", "empty")
ACCOUNT = "account"
KEYS = frozenset({ACCOUNT, "exception", "user", *FOLDERS})
REASON = "reason"
NAME = "name"

_FIXED = ("object.spec.containers", "object.spec.?initContainers.orValue([])")
_ADDED = "object.spec.?ephemeralContainers.orValue([])"
_NO_ROOT = (
    "{}.all(c, c.?securityContext.?runAsNonRoot"
    ".or(object.spec.?securityContext.?runAsNonRoot).orValue(false)"
    " && c.?securityContext.?runAsUser"
    ".or(object.spec.?securityContext.?runAsUser).orValue(1) != 0)"
)
_NO_RISE = (
    "{}.all(c, !c.?securityContext.?allowPrivilegeEscalation.orValue(true)"
    " && 'ALL' in c.?securityContext.?capabilities.?drop.orValue([]))"
)
_MAKER = {
    "DaemonSet": ("DaemonSet", "daemon-set-controller", "o.name == '{}'"),
    "Deployment": (
        "ReplicaSet",
        "replicaset-controller",
        "o.name.matches('^{}-[a-z0-9]+$')",
    ),
    "Job": ("Job", "job-controller", "o.name == '{}'"),
}


def where(role: str) -> str:
    return f"roles/{role}/{ROLE_FILE_META_SERVICES}"


def problems(declared: Any) -> list[str]:
    """
    Args:
        declared: the ``rights`` block of one service.

    Returns:
        What is wrong with it, one line each.
    """
    if not isinstance(declared, Mapping):
        return ["rights must be a mapping"]
    found = [
        f"rights.{key} is unknown, known are {', '.join(sorted(KEYS))}"
        for key in sorted(set(declared) - KEYS)
    ]
    if "user" in declared:
        uid, colon, gid = str(declared["user"]).partition(":")
        if (
            not isinstance(declared["user"], str)
            or not uid.isdigit()
            or (colon and not gid.isdigit())
        ):
            found.append(
                'rights.user must be numbers in quotes, such as "1000:1000"; '
                "without quotes YAML reads 10:20 as 620"
            )
        elif int(uid) == 0 and "exception" not in declared:
            found.append("rights.user is root, which needs rights.exception.reason")
    for key in FOLDERS:
        folders = declared.get(key, [])
        if not isinstance(folders, list) or any(
            not isinstance(path, str)
            or not path.startswith("/")
            or path == "/"
            or ".." in path.split("/")
            for path in folders
        ):
            found.append(f"rights.{key} must list absolute folders below /")
    if ACCOUNT in declared:
        account = declared[ACCOUNT] if isinstance(declared[ACCOUNT], Mapping) else {}
        reason = account.get(REASON)
        if not is_dns_label(account.get(NAME)):
            found.append(
                "rights.account.name must be the name of a service account, in "
                "small letters, digits and dashes"
            )
        elif not isinstance(reason, str) or not reason.strip():
            found.append(
                "rights.account must name in reason what the pod asks the API of "
                "the cluster for"
            )
        elif set(account) != {NAME, REASON}:
            found.append("rights.account knows only the keys name and reason")
    if "exception" in declared:
        exception = declared["exception"]
        reason = exception.get(REASON) if isinstance(exception, Mapping) else None
        if not isinstance(reason, str) or not reason.strip():
            found.append(
                "rights.exception must name in reason why the service cannot run "
                "without root"
            )
        elif set(exception) != {REASON}:
            found.append("rights.exception knows only the key reason")
    return found


def declared_rights(role: str, services: Mapping[str, Any]) -> dict[str, Rights]:
    """
    Args:
        role: the role id, for an error.
        services: the services of the role's configuration.

    Returns:
        The rights of every service that has a ``rights`` block.

    Raises:
        RenderError: a block has an unknown key, a wrong value, or an exception
            or a service account without its reason.
    """
    result = {}
    for name, service in services.items():
        if not isinstance(service, Mapping) or "rights" not in service:
            continue
        declared = service["rights"]
        for problem in problems(declared):
            raise RenderError(f"{role}: service {name!r} in {where(role)}: {problem}")
        result[name] = Rights(
            user=str(declared["user"]) if "user" in declared else None,
            writable=tuple(declared.get("writable", ())),
            filled=tuple(declared.get("filled", ())),
            empty=tuple(declared.get("empty", ())),
            reason=(declared.get("exception") or {}).get(REASON),
            account=(declared.get(ACCOUNT) or {}).get(NAME),
        )
    return result


def embedded(role: str, ask: Callable[..., Any]) -> dict[str, tuple[str, str]]:
    """
    Args:
        role: the role id.
        ask: runs a lookup and returns its value, given its name and terms.

    Returns:
        For each Compose service that ``sys-svc-compose/templates/base.yml.j2``
        takes from the template of another role, that role and its service key.
    """
    found = {}
    if ask("database", role, "local"):
        kind = ask("database", role, "type")
        found[ask("database", role, "host")] = (ask("database", role, "id"), kind)
    if ask("objstore", role, "local"):
        store = ask("objstore", role, "engine")
        found[store] = (ask("objstore", role, "id"), store)
    gated = ask("sso", role, "is_proxy_gated")
    if gated or ask("engine", "redis", role, "local"):
        found["redis"] = (ENGINES["redis"]["svc"], "redis")
    if gated:
        for instance in ask("sso", role, "proxy_instances"):
            found[instance["service"]] = LOGIN_PROXY
    return found


def _misfit(provider: str, key: str, rights: Rights, user: str) -> str | None:
    """
    Args:
        provider: the role that provides the service.
        key: the key of the service there.
        rights: what that role declares for it.
        user: the user the Compose file names, ``0`` for none.

    Returns:
        Why a role that takes the service cannot run it with these rights.
    """
    if rights.reason is not None:
        return (
            f"the exception in {where(provider)} lets {key} run as root in "
            f"{provider} only"
        )
    if rights.account is not None:
        return (
            f"rights.account in {where(provider)} names a service account, which "
            f"exists in {provider} only"
        )
    numbered = user.partition(":")[0] not in ("0", "root")
    if rights.user is None and not numbered:
        return (
            "no pod runs as root; write the number of its user into "
            f'{where(provider)}, below {key}: rights: {{user: "1000:1000"}}'
        )
    if rights.user is not None and numbered:
        return (
            f"the compose file names {user!r} and rights.user in {where(provider)} "
            f"names {rights.user!r}; keep one of them"
        )
    return None


def role_rights(
    role: str,
    services: Mapping[str, Any],
    composed: Mapping[str, Mapping[str, Any]],
    ask: Callable[..., Any],
) -> dict[str, Rights]:
    """
    Args:
        role: the role id.
        services: the services of the role's configuration.
        composed: the services of its Compose model.
        ask: runs a lookup and returns its value, given its name and terms.

    Returns:
        The rights the role declares, and for each service it takes from the
        template of another role those that role declares. What the role itself
        declares for such a service counts alone, below the name in the Compose
        file or below the key the providing role has it under.

    Raises:
        RenderError: a block is wrong, the providing role names no user or a
            second one, or it has an exception or a service account, which count
            in its own namespace only.
    """
    result = declared_rights(role, services)
    for name, (provider, key) in embedded(role, ask).items():
        if name in result or name not in composed:
            continue
        if key in result and key not in composed:
            result[name] = result[key]
            continue
        block = ask("config", provider, f"services.{key}.rights", {})
        rights = declared_rights(provider, {key: {"rights": block}})[key]
        user = str(composed[name].get("user") or 0)
        if misfit := _misfit(provider, key, rights, user):
            raise RenderError(f"{role}: service {name!r}: key 'user': {misfit}")
        result[name] = rights
    return result


def _made_by(workload: Mapping[str, Any]) -> str:
    name = workload["metadata"]["name"]
    label = workload["metadata"]["labels"][SERVICE_LABEL]
    owner, controller, named = _MAKER[workload["kind"]]
    return (
        f"(object.metadata.?labels[?'{SERVICE_LABEL}'].orValue('') == '{label}'"
        " && request.userInfo.username in ['system:kube-controller-manager',"
        f" 'system:serviceaccount:kube-system:{controller}']"
        " && object.metadata.?ownerReferences.orValue([]).exists(o,"
        f" o.kind == '{owner}' && {named.format(name)}))"
    )


def exception_policy(
    role: str, workloads: Iterable[Mapping[str, Any]], labels: Mapping[str, str]
) -> list[dict[str, Any]]:
    """
    Args:
        role: the role id, which is also the namespace.
        workloads: the workloads that may run as root.
        labels: the labels every object of the role carries.

    Returns:
        The admission policy of a namespace with an exception, and its binding.
        A pod runs as root only when the cluster makes it for a named workload,
        and a container that is added to a running pod never does. No pod uses
        the network of its server, and every container drops its capabilities.
    """
    held = sorted(workloads, key=lambda item: item["metadata"]["name"])
    named = " || ".join(_made_by(item) for item in held)
    kept = " and ".join(item["metadata"]["labels"][SERVICE_LABEL] for item in held)
    no_root = " && ".join(_NO_ROOT.format(part) for part in _FIXED)
    no_rise = " && ".join(_NO_RISE.format(part) for part in (*_FIXED, _ADDED))
    name = f"{role}-exception"
    head = {
        "apiVersion": "admissionregistration.k8s.io/v1",
        "metadata": {"name": name, "labels": dict(labels)},
    }
    return [
        {
            **head,
            "kind": ADMISSION_POLICY,
            "spec": {
                "failurePolicy": "Fail",
                "matchConstraints": {
                    "resourceRules": [
                        {
                            "apiGroups": [""],
                            "apiVersions": ["v1"],
                            "operations": ["CREATE", "UPDATE"],
                            "resources": ["pods", "pods/ephemeralcontainers"],
                        }
                    ]
                },
                "validations": [
                    {
                        "expression": "!object.spec.?hostNetwork.orValue(false)",
                        "message": f"{role}: no pod may use the network of its server",
                    },
                    {
                        "expression": no_rise,
                        "message": f"{role}: every container drops all capabilities "
                        "and forbids a rise of rights",
                    },
                    {
                        "expression": "request.operation == 'UPDATE' || "
                        f"({no_root}) || {named}",
                        "message": f"{role}: only {kept} may run as root, by the "
                        f"exception in {where(role)}",
                    },
                    {
                        "expression": _NO_ROOT.format(_ADDED),
                        "message": f"{role}: a container added to a running pod may "
                        "not run as root",
                    },
                ],
            },
        },
        {
            **head,
            "kind": f"{ADMISSION_POLICY}Binding",
            "spec": {
                "policyName": name,
                "validationActions": ["Deny"],
                "matchResources": {
                    "namespaceSelector": {"matchLabels": {NAMESPACE_LABEL: role}}
                },
            },
        },
    ]
