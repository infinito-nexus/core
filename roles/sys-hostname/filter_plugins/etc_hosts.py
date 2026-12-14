from __future__ import annotations

from ansible.errors import AnsibleFilterError

from utils.domains.etc_hosts import block_lines, entry_errors

CONFIG_PATH = "applications.sys-hostname.services.hosts"


def etc_hosts_lines(entries, self_resolve_names) -> list[str]:
    """Args:
        entries: the ``services.hosts.entries`` list of ``{ip, names}``.
        self_resolve_names: the deploy domains to map to 127.0.0.1, empty
            when ``services.hosts.self_resolve`` is off.

    Returns:
        The block lines, empty when there is nothing to manage.

    Raises:
        AnsibleFilterError: an entry has no valid IP or no valid names.
    """
    errors = entry_errors(entries)
    if errors:
        raise AnsibleFilterError(
            "; ".join(f"{CONFIG_PATH}.{error}" for error in errors)
        )
    return block_lines(entries, self_resolve_names)


class FilterModule:
    def filters(self):
        return {"etc_hosts_lines": etc_hosts_lines}
