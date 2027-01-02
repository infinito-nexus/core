"""Load in the parent of a play what each forked worker would load again."""

from __future__ import annotations

from ansible.plugins.callback import CallbackBase
from ansible.plugins.loader import filter_loader, test_loader

from utils.cache.forks import REPORTS

DOCUMENTATION = """
name: warm_workers
type: aggregate
short_description: Loads filters, tests and role defaults once per play
description:
  - Ansible forks a worker per task and host. Without this plugin each of them
    imports every filter plugin again and parses the C(meta/) files of every
    role again.
  - Before a task starts, the parent loads the filter and test plugins and takes
    over the role defaults a worker has built. The next workers inherit both.
requirements:
  - enable in configuration
"""


class CallbackModule(CallbackBase):
    CALLBACK_VERSION = 2.0
    CALLBACK_TYPE = "aggregate"
    CALLBACK_NAME = "warm_workers"
    CALLBACK_NEEDS_ENABLED = True

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        REPORTS.listen()

    def _warm(self) -> None:
        filter_loader.get("bool")
        test_loader.get("defined")
        REPORTS.take()

    def v2_playbook_on_task_start(self, task, is_conditional) -> None:
        self._warm()

    def v2_playbook_on_handler_task_start(self, task) -> None:
        self._warm()
