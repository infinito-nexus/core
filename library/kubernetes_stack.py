"""Apply the manifests of one role and wait until they run.

A workload that is gone from the manifests ends before the new ones start, so
that two never share a volume. Everything else that is gone is deleted last.

Args:
    namespace: the namespace of the role.
    labels: the labels every object of the role carries; an existing namespace
        without them belongs to someone else and is refused.
    manifests: JSON text of ``{"base": [...], "waves": [[...], ...]}``. The base
        starts with the namespace; each wave runs before the next is applied.
    timeout: seconds one wave may take, and the end of what is gone.
    grace: seconds a container may stay in a state it does not leave by itself.
    recreate: whether pods that did not change start anew as well.
    kubeconfig: path of the access file of a customer's cluster. Without it
        kubectl finds its own.

Returns:
    changed: whether an object was created, changed or deleted.
    changed_objects: ``Kind/name`` of each object created or changed.
    deleted_objects: ``Kind/name`` of each object deleted. A volume claim that
        is gone from the manifests is kept.
    warnings: a line for each volume that stays smaller than asked, or in
        another class.
"""

from ansible.module_utils.basic import AnsibleModule
from ansible.module_utils.kubernetes.cluster import caller
from ansible.module_utils.kubernetes.stack import CLUSTER_KINDS, KINDS, Stack, finish

ARGUMENT_SPEC = {
    "namespace": {"type": "str", "required": True},
    "labels": {"type": "dict", "required": True},
    "manifests": {"type": "str", "required": True, "no_log": True},
    "timeout": {"type": "int", "required": True},
    "grace": {"type": "int", "required": True},
    "recreate": {"type": "bool", "required": True},
    "kubeconfig": {"type": "path"},
}


def main():
    module = AnsibleModule(argument_spec=ARGUMENT_SPEC, supports_check_mode=False)
    params = module.params
    kubeconfig = params["kubeconfig"]
    kinds = KINDS if kubeconfig else (*KINDS, *CLUSTER_KINDS)
    stack = Stack(
        caller(module, kubeconfig), params["namespace"], params["labels"], kinds
    )
    finish(module, stack, params["recreate"])


if __name__ == "__main__":
    main()
