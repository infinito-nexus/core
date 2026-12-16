"""lookup('role_commit', 'web-app-cst-<name>')

Args:
    application_id: a custom role the pull placed under ``roles/``.

Returns:
    The full commit SHA the pull resolved the source's pinned
    ``source.version`` to, as recorded in the role's pull marker.
"""

# nocheck: lookup-external-consumer -- called by pulled web-app-cst-* roles

from __future__ import annotations

import re
from typing import Any

from ansible.errors import AnsibleError
from ansible.plugins.lookup import LookupBase

from utils.roles.custom import CustomRoleError, placed_marker

_COMMIT = re.compile(r"[0-9a-f]{40}", re.ASCII)


class LookupModule(LookupBase):
    def run(
        self, terms: list[Any], variables: dict[str, Any] | None = None, **kwargs: Any
    ) -> list[str]:
        if len(terms) != 1:
            raise AnsibleError(
                "lookup('role_commit', application_id) takes exactly one term"
            )
        application_id = str(terms[0])
        try:
            fields = placed_marker(
                (variables or {}).get("playbook_dir"), application_id
            )
        except CustomRoleError as exc:
            raise AnsibleError(f"lookup('role_commit'): {exc}") from exc
        commit = fields.get("commit", "")
        if not _COMMIT.fullmatch(commit):
            raise AnsibleError(
                f"lookup('role_commit'): the pull of {application_id} recorded no commit; "
                "pin applications."
                f"{application_id}.source.version to a tag or a full commit SHA and pull again"
            )
        return [commit]
