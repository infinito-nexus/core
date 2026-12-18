from __future__ import annotations

import re
from typing import Any

from ansible.module_utils.parsing.convert_bool import boolean
from ansible.plugins.lookup import LookupBase

_CODE_RE = re.compile(r"[(]([0-9]+)[)]")


def whodata_state(
    log: str, mode: str, active: bool, started: str, codes: dict[str, str]
) -> str:
    """Return the who-data state line the agent reports to the manager.

    Args:
        log: syscheckd's ossec.log lines since its last start, newest first.
        mode: ``WAZUH_AGENT_FIM_WHODATA_MODE`` (``auto``, ``true`` or ``false``).
        active: whether who-data is switched on for this host.
        started: the line syscheckd writes when it starts.
        codes: syscheckd message code to the state it stands for, in priority order.

    Returns:
        ``whodata=<state> reason=<reason>``, or the state of the first code found in ``log``.
    """
    if not active:
        reason = "no-bpf-lsm" if mode == "auto" else "switched-off"
        return f"whodata=unavailable reason={reason}"
    if started not in log:
        return "whodata=unknown reason=no-syscheckd-start-in-log"
    found = set(_CODE_RE.findall(log))
    return next(
        (state for code, state in codes.items() if code in found),
        "whodata=unknown reason=no-verdict-in-log",
    )


class LookupModule(LookupBase):
    def run(
        self,
        terms: list[Any],
        variables: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> list[str]:
        vars_ = variables or getattr(self._templar, "available_variables", {}) or {}

        def resolve(name: str) -> Any:
            return self._templar.template(vars_[name])

        return [
            whodata_state(
                log=str(terms[0]),
                mode=str(resolve("WAZUH_AGENT_FIM_WHODATA_MODE")),
                active=boolean(resolve("WAZUH_AGENT_FIM_WHODATA_ACTIVE"), strict=False),
                started=str(resolve("WAZUH_AGENT_SYSCHECK_STARTED")),
                codes={
                    str(k): str(v)
                    for k, v in resolve("WAZUH_AGENT_WHODATA_CODES").items()
                },
            )
        ]
