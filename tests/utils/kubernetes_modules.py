from __future__ import annotations

import importlib
import importlib.util
import sys
from typing import TYPE_CHECKING

from utils import PROJECT_ROOT

if TYPE_CHECKING:
    from types import ModuleType

SHARED = (
    "kubernetes",
    "kubernetes.cluster",
    "kubernetes.probe",
    "kubernetes.probe.pods",
    "kubernetes.probe.objects",
    "kubernetes.ranges",
    "kubernetes.status",
    "kubernetes.stack",
)


def load_module(name: str) -> ModuleType:
    """
    Args:
        name: a module below ``library`` that talks to a cluster.

    Returns:
        The module, with the shared code it imports from ``ansible.module_utils``
        served from ``utils``, as ``ansible.cfg`` does it for a deploy.
    """
    for part in SHARED:
        shared = importlib.import_module(f"utils.{part}")
        sys.modules.setdefault(f"ansible.module_utils.{part}", shared)
    path = PROJECT_ROOT / "library" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"library_{name}", str(path))
    if spec is None or spec.loader is None:
        raise ImportError(f"Could not load: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
