"""The choice of a role between images of any origin and named image origins."""

from __future__ import annotations

from ansible.errors import AnsibleFilterError

from utils.roles.applications.config import get


def allows_any_image(applications: dict, application_id: str) -> bool:
    """Returns whether the role keeps ``img-src * data: blob:``, the default."""
    key = "csp.flags.img-src"
    flags = get(applications, application_id, key, False, {"any-origin": True})
    if list(flags) != ["any-origin"] or not isinstance(flags["any-origin"], bool):
        raise AnsibleFilterError(
            f"{application_id}: {key} takes only any-origin with true or false, "
            f"not {flags}"
        )
    return flags["any-origin"]
