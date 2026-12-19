from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.lookup import LookupBase

LOG_LABEL = "DOCKER_LOG_LABEL"
DAEMON_TAG = "{{.Name}}"


def render_logging(application_id: str) -> str:
    """
    Args:
        application_id: the role whose container this is; tag and label value.

    Returns:
        The service's ``logging:`` and ``labels:`` blocks as YAML text: the
        container logs to journald with ``application_id`` as tag and as the
        label ``DOCKER_LOG_LABEL``, the two fields any journal reader
        attributes a line through.
    """
    return (
        "logging:\n"
        "  driver: journald\n"
        "  options:\n"
        f'    tag: "{application_id}"\n'
        f'    labels: "{LOG_LABEL}"\n'
        "labels:\n"
        f'  {LOG_LABEL}: "{application_id}"'
    )


def daemon_log_opts() -> dict[str, str]:
    """
    Returns:
        The Docker daemon's default journald log-opts: the label every compose container carries, so the daemon logs it for
        each container, and the container name as tag for containers outside
        compose, which carry no ``application_id``.
    """
    return {"tag": DAEMON_TAG, "labels": LOG_LABEL}


class LookupModule(LookupBase):
    def run(
        self,
        terms: list[Any] | None,
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[Any]:
        if terms:
            if list(terms) != ["daemon"]:
                raise AnsibleError(
                    f"container_logging: the only term is 'daemon', got {terms!r}"
                )
            return [daemon_log_opts()]
        vars_ = variables or getattr(self._templar, "available_variables", {}) or {}
        return [render_logging(str(self._templar.template(vars_["application_id"])))]
