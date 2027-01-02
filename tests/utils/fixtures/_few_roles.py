from __future__ import annotations

import os
from pathlib import Path

from ansible.plugins.callback import CallbackBase

from utils.cache import base

base.ROLES_DIR = Path(os.environ["FAKE_ROLES"])


class CallbackModule(CallbackBase):
    CALLBACK_VERSION = 2.0
    CALLBACK_TYPE = "aggregate"
    CALLBACK_NAME = "few_roles"
    CALLBACK_NEEDS_ENABLED = False
