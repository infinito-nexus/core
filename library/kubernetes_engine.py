"""
Args:
    namespace: the namespace the objects belong to.
    labels: the labels every object carries; an existing namespace without them
        belongs to someone else and is refused.
    part: what the objects belong to when several deploys share the namespace,
        such as one app in the namespace of its database. Each object carries it
        as ``infinito.nexus/part``, and only those with the same value are
        compared with the manifests. Empty for the objects without that label.
    manifests: JSON text of ``{"base": [...], "waves": [[...], ...]}``, as for
        ``kubernetes_stack``.
    kinds: the kinds the manifests use beside those of ``kubernetes_stack``. A
        kind of an add-on carries its group, as in ``Cluster.postgresql.cnpg.io``.
    kept: the kinds that stay when they are gone from the manifests, because
        their data goes with them. A volume claim always stays.
    lost: the names of the servers that do not answer, and an empty one when the
        cluster has too few servers. The deploy does not wait for the instance of
        a database cluster on one of them or without a server, and warns.
    timeout: seconds one wave may take, and the end of what is gone.
    grace: seconds an object may stay in a state it does not leave by itself.
    kubeconfig: path of the access file of a customer's cluster. Without it
        kubectl finds its own.

Returns:
    changed: whether an object was created, changed or deleted.
    changed_objects: ``Kind/name`` of each object created or changed.
    deleted_objects: ``Kind/name`` of each object deleted.
"""

from ansible.module_utils.basic import AnsibleModule
from ansible.module_utils.kubernetes.cluster import caller
from ansible.module_utils.kubernetes.stack import KINDS, Stack, finish

ARGUMENT_SPEC = {
    "namespace": {"type": "str", "required": True},
    "labels": {"type": "dict", "required": True},
    "part": {"type": "str", "required": True},
    "manifests": {"type": "str", "required": True, "no_log": True},
    "kinds": {"type": "list", "elements": "str", "required": True},
    "kept": {"type": "list", "elements": "str", "required": True},
    "lost": {"type": "list", "elements": "str", "required": True},
    "timeout": {"type": "int", "required": True},
    "grace": {"type": "int", "required": True},
    "kubeconfig": {"type": "path"},
}


def main():
    module = AnsibleModule(argument_spec=ARGUMENT_SPEC, supports_check_mode=False)
    params = module.params
    stack = Stack(
        caller(module, params["kubeconfig"]),
        params["namespace"],
        params["labels"],
        (*KINDS, *params["kinds"]),
        part=params["part"],
        kept=params["kept"],
        lost=params["lost"],
    )
    if params["lost"]:
        gone = ", ".join(name or "a server that was removed" for name in params["lost"])
        module.warn(
            f"{gone} does not answer. The deploy goes on "
            "without an instance there, so no other server may be lost now"
        )
    finish(module, stack, recreate=False)


if __name__ == "__main__":
    main()
