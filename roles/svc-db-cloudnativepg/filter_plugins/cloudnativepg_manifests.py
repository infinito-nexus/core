from __future__ import annotations

import copy
from typing import TYPE_CHECKING, Any

from utils.cache.yaml import load_yaml_all_str
from utils.kubernetes.model import (
    MANAGED_LABEL,
    MANAGER,
    ROLE_LABEL,
    namespace_labels,
)
from utils.kubernetes.policy import addresses, namespaces, role_policy
from utils.kubernetes.servers import tolerations
from utils.kubernetes.stack import PART_LABEL
from utils.roles.db.cloudnativepg.objects import resources

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping

ACCOUNT = "cnpg-manager"
RIGHTS = "rbac.authorization.k8s.io"
WEBHOOKS = ("MutatingWebhookConfiguration", "ValidatingWebhookConfiguration")
WEBHOOK_RESOURCES = {f"{kind.lower()}s" for kind in WEBHOOKS}
CLUSTER_WIDE = {"nodes", "clusterimagecatalogs", *WEBHOOK_RESOURCES}
OWN_WRITTEN = {"configmaps", "events", "leases", "secrets"}
OWN_READ = {"deployments", "endpointslices", "services"}
READ = {"get", "list", "watch"}


def _documents(text: str) -> dict[str, list[dict[str, Any]]]:
    found: dict[str, list[dict[str, Any]]] = {}
    for item in load_yaml_all_str(text):
        if item:
            found.setdefault(item["kind"], []).append(item)
    return found


def _carrying(item: dict[str, Any], labels: Mapping[str, str]) -> dict[str, Any]:
    metadata = item["metadata"]
    metadata["labels"] = {**(metadata.get("labels") or {}), **labels}
    return item


def _rules(
    documents: Mapping[str, list[dict[str, Any]]], wanted: Callable[[str], bool]
) -> list[dict[str, Any]]:
    manager = next(
        item for item in documents["ClusterRole"] if item["metadata"]["name"] == ACCOUNT
    )
    names = [
        item["metadata"]["name"]
        for kind in WEBHOOKS
        for item in documents.get(kind, ())
    ]
    rules = []
    for rule in manager["rules"]:
        named = [name for name in rule["resources"] if wanted(name)]
        if not named:
            continue
        kept = {**rule, "resources": named}
        if set(named) <= WEBHOOK_RESOURCES:
            kept["resourceNames"] = names
        rules.append(kept)
    return rules


def _bound(
    kind: str, name: str, labels: Mapping[str, str], **place: str
) -> dict[str, Any]:
    return {
        "apiVersion": f"{RIGHTS}/v1",
        "kind": kind,
        "metadata": {"name": name, "labels": dict(labels), **place},
    }


def _granted(
    scope: str,
    role: str,
    rules: list[dict[str, Any]],
    labels: Mapping[str, str],
    **place: str,
) -> list[dict[str, Any]]:
    """
    Args:
        scope: ``ClusterRole`` or ``Role``.
        role: the role of the operator, which is also the namespace it runs in.
        rules: what its account may do.
        labels: the labels of both objects.
        place: the namespace the rights are about, none for the whole cluster.

    Returns:
        The rights and the object that gives them to the account.
    """
    return [
        {**_bound(scope, ACCOUNT, labels, **place), "rules": rules},
        {
            **_bound(f"{scope}Binding", ACCOUNT, labels, **place),
            "roleRef": {"apiGroup": RIGHTS, "kind": scope, "name": ACCOUNT},
            "subjects": [
                {"kind": "ServiceAccount", "name": ACCOUNT, "namespace": role}
            ],
        },
    ]


def cloudnativepg_rights(text: str, role: str, engine: str) -> dict[str, Any]:
    """
    Args:
        text: the release manifest.
        role: the role of the operator.
        engine: the role of a database the operator serves.

    Returns:
        ``base`` and ``waves`` with what the operator may do in the namespace of
        the engine. The namespace comes along, because the operator does not
        start before it can read it.
    """
    documents = _documents(text)
    labels = {ROLE_LABEL: engine, MANAGED_LABEL: MANAGER, PART_LABEL: role}
    namespace = {
        "apiVersion": "v1",
        "kind": "Namespace",
        "metadata": {"name": engine, "labels": namespace_labels(engine)},
    }
    rules = _rules(documents, lambda name: name not in CLUSTER_WIDE)
    return {
        "base": [namespace, *_granted("Role", role, rules, labels, namespace=engine)],
        "waves": [],
    }


def _policies(role: str, settings: Mapping[str, Any]) -> list[dict[str, Any]]:
    servers = addresses(settings["closed_ranges"])
    return [
        role_policy(
            role,
            "closed",
            {},
            policyTypes=["Ingress", "Egress"],
            ingress=[
                {
                    "from": servers,
                    "ports": [{"port": settings["webhook_port"], "protocol": "TCP"}],
                }
            ],
            egress=[
                dict(settings["dns_rule"]),
                {
                    "to": servers,
                    "ports": [{"port": settings["api_port"], "protocol": "TCP"}],
                },
                {
                    "to": [namespaces(settings["engines"])],
                    "ports": [{"port": settings["status_port"], "protocol": "TCP"}],
                },
            ],
        )
    ]


def _reading(rules: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {**rule, "verbs": [verb for verb in rule["verbs"] if verb in READ]}
        for rule in rules
    ]


def _deployment(
    found: dict[str, Any], role: str, settings: Mapping[str, Any]
) -> dict[str, Any]:
    result = copy.deepcopy(found)
    spec = result["spec"]
    pod = spec["template"]["spec"]
    manager = pod["containers"][0]
    marks = spec["selector"]["matchLabels"]
    spec["replicas"] = settings["replicas"]
    spec["strategy"] = {
        "type": "RollingUpdate",
        "rollingUpdate": {"maxSurge": 0, "maxUnavailable": 1},
    }
    spec["template"]["metadata"]["labels"].update(
        {ROLE_LABEL: role, MANAGED_LABEL: MANAGER}
    )
    pod["affinity"] = {
        "podAntiAffinity": {
            "requiredDuringSchedulingIgnoredDuringExecution": [
                {
                    "labelSelector": {"matchLabels": dict(marks)},
                    "topologyKey": "kubernetes.io/hostname",
                }
            ]
        }
    }
    pod["tolerations"] = tolerations(settings["node_loss_seconds"])
    manager["image"] = settings["image"]
    manager["imagePullPolicy"] = "IfNotPresent"
    manager["env"] = [
        {**entry, "value": settings["image"]}
        if entry["name"] == "OPERATOR_IMAGE_NAME"
        else entry
        for entry in manager["env"]
    ] + [{"name": "WATCH_NAMESPACE", "value": ",".join(settings["engines"])}]
    manager["resources"] = resources(settings)
    return result


def cloudnativepg_manifests(text: str, settings: Mapping[str, Any]) -> dict[str, Any]:
    """
    Args:
        text: the release manifest.
        settings: ``role``, ``image``, ``replicas``, ``cpus``, ``mem_limit`` and
            ``mem_reservation`` of the operator, ``engines`` with the roles it
            serves, ``node_loss_seconds`` until its pod leaves a silent server,
            ``webhook_port``, ``api_port`` and ``status_port``, the addresses of
            the cluster as ``closed_ranges`` and ``dns_rule``.

    Returns:
        ``base`` and ``waves`` of the operator: first the kinds it brings, then
        its account, its rights and its settings, then the program itself. The
        account reads Secrets in its own namespace and in those of the engines.
    """
    role = settings["role"]
    documents = _documents(text)
    labels = {ROLE_LABEL: role, MANAGED_LABEL: MANAGER}
    namespace = {
        "apiVersion": "v1",
        "kind": "Namespace",
        "metadata": {"name": role, "labels": namespace_labels(role)},
    }
    placed = [
        item
        for kind in ("ServiceAccount", "ConfigMap", "Service")
        for item in documents[kind]
    ]
    for item in placed:
        item["metadata"]["namespace"] = role
    hooks = [item for kind in WEBHOOKS for item in documents[kind]]
    for hook in (hook for item in hooks for hook in item["webhooks"]):
        hook["clientConfig"]["service"]["namespace"] = role
    deployment = _deployment(documents["Deployment"][0], role, settings)
    deployment["metadata"]["namespace"] = role
    return {
        "base": [
            namespace,
            *_policies(role, settings),
            *(_carrying(item, labels) for item in placed),
            *_granted(
                "ClusterRole",
                role,
                _rules(documents, lambda name: name in CLUSTER_WIDE),
                labels,
            ),
            *_granted(
                "Role",
                role,
                [
                    *_rules(documents, lambda name: name in OWN_WRITTEN),
                    *_reading(_rules(documents, lambda name: name in OWN_READ)),
                ],
                labels,
                namespace=role,
            ),
            *(_carrying(item, labels) for item in hooks),
        ],
        "waves": [
            [_carrying(item, labels) for item in documents["CustomResourceDefinition"]],
            [_carrying(deployment, labels)],
        ],
    }


class FilterModule:
    def filters(self) -> dict[str, Any]:
        return {
            "cloudnativepg_manifests": cloudnativepg_manifests,
            "cloudnativepg_rights": cloudnativepg_rights,
        }
