"""Lookup `container_logging`: the journald logging contract of every container.

Every compose service logs to journald with its role's ``application_id`` as
tag and as the container label ``DOCKER_LOG_LABEL``, which the journald driver
copies into every entry. Wazuh and any other journal reader attribute a line
through these two fields, independent of whether the role opts into Wazuh.

Call sites:

    {{ lookup('container_logging') | indent(4) }}        the service's logging and labels block
    {{ lookup('container_logging', 'daemon') | to_json }}  the Docker daemon's default log-opts
"""

from __future__ import annotations

from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.lookup import LookupBase

LOG_LABEL = "DOCKER_LOG_LABEL"
DAEMON_TAG = "{{.Name}}"


def render_logging(application_id: str) -> str:
    """Return the service's ``logging:`` and ``labels:`` blocks as YAML text.

    Args:
        application_id: the role whose container this is; tag and label value.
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
    """Return the Docker daemon's default journald log-opts.

    Returns:
        The label every compose container carries, so the daemon logs it for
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
