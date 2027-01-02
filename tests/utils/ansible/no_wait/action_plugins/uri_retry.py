"""The retrying request of the project, which asks once more and does not wait."""

from __future__ import annotations

from plugins.action.uri_retry import ActionModule as ProjectActionModule


class ActionModule(ProjectActionModule):
    DEFAULT_RETRIES = 1
    DEFAULT_DELAY = 0
