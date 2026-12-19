import unittest.mock as mock

from plugins.action.package_install import ActionModule
from utils.cache.files import PROJECT_ROOT
from utils.cache.yaml import load_yaml_any
from utils.packages.plan import HOST_ARCHITECTURE_VAR

QUERY = "ansible.builtin.command"
BY_KERNEL = load_yaml_any(str(PROJECT_ROOT / "group_vars" / "all" / "00_general.yml"))[
    HOST_ARCHITECTURE_VAR
]


def modules(execute) -> list[str]:
    return [call.kwargs["module_name"] for call in execute.call_args_list]


def action_for(args) -> ActionModule:
    action = ActionModule.__new__(ActionModule)
    action._task = mock.Mock(args=args)
    return action
