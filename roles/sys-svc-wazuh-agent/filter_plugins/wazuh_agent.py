from __future__ import annotations

from utils.packages.source_files import source_files
from utils.roles.applications.wazuh.agents import (
    agent_port,
    endpoint_host,
    enrolment_reason,
)


class FilterModule:
    def filters(self):
        return {
            "wazuh_agent_port": agent_port,
            "wazuh_endpoint_host": endpoint_host,
            "wazuh_enrolment_reason": enrolment_reason,
            "wazuh_source_files": source_files,
        }
