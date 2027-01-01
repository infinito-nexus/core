"""The app a lab runs beside the role under test."""

from __future__ import annotations

import os

from utils.modes import KUBERNETES

LIGHTEST = "lightest"
KUBERNETES_BESIDE: dict[str, str] = {
    "svc-bkp-kubernetes-2-local": "svc-db-typesense",
}


def named_consumer(app_id: str) -> str | None:
    """
    Args:
        app_id: the role under test.

    Returns:
        The app a lab runs beside it by name: the one of ``SWARM_LAB_CONSUMER``,
        else on Kubernetes the one of ``KUBERNETES_BESIDE``.
    """
    asked = os.environ.get("SWARM_LAB_CONSUMER")
    if asked and asked != LIGHTEST:
        return asked
    is_kubernetes = os.environ.get("INFINITO_DEPLOY_MODE") == KUBERNETES
    return KUBERNETES_BESIDE.get(app_id) if is_kubernetes else None
