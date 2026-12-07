from __future__ import annotations

from plugins.lookup.debug import ModeSwitchLookup
from utils.roles.mode_switches import MODE_SWITCHES, VALIDATE_SWITCH


class LookupModule(ModeSwitchLookup):
    SWITCH = VALIDATE_SWITCH
    GLOBAL = MODE_SWITCHES[VALIDATE_SWITCH]
