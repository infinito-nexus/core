"""The calls to a cluster and the words of its API that several modules share.

Trip-wire: the modules import it as ``ansible.module_utils.kubernetes.cluster``,
and Ansible ships it to the target without the rest of the repository. It may
import nothing from ``utils``.
"""

from __future__ import annotations

from typing import Any

ENFORCE_LABEL = "pod-security.kubernetes.io/enforce"
WARN_LABEL = "pod-security.kubernetes.io/warn"
RESTRICTED = "restricted"
BASELINE = "baseline"
DEFAULT_CLASS = "storageclass.kubernetes.io/is-default-class"
NAMESPACE_LABEL = "kubernetes.io/metadata.name"
ADMISSION_POLICY = "ValidatingAdmissionPolicy"
RESTORE_MARK = "infinito.nexus/stopped-by-restore"


class ClusterError(Exception):
    """A call to the cluster failed, or it does not do what a role needs."""


def caller(module: Any, kubeconfig: str | None = None) -> Any:
    """
    Args:
        module: the ``AnsibleModule`` that runs.
        kubeconfig: path of an access file. Without it kubectl finds its own.

    Returns:
        A function that calls kubectl with arguments and optional stdin, returns
        its output and raises ``ClusterError`` when it fails.
    """
    kubectl = module.get_bin_path("kubectl", required=True, opt_dirs=["/usr/local/bin"])
    call = [kubectl, *(["--kubeconfig", kubeconfig] if kubeconfig else [])]

    def run(arguments: list[str], data: str | None = None) -> str:
        code, output, error = module.run_command([*call, *arguments], data=data)
        if code:
            raise ClusterError(f"kubectl {arguments[0]}: {error.strip()}")
        return output

    return run


def default_class(classes: list[dict[str, Any]]) -> str | None:
    """
    Args:
        classes: the StorageClasses as the cluster lists them.

    Returns:
        The name of the default one, None when the cluster has none.
    """
    for item in classes:
        if (item["metadata"].get("annotations") or {}).get(DEFAULT_CLASS) == "true":
            return item["metadata"]["name"]
    return None
