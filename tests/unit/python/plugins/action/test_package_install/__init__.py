import unittest.mock as mock

from plugins.action.package_install import ActionModule

QUERY = "ansible.builtin.command"


def modules(execute) -> list[str]:
    return [call.kwargs["module_name"] for call in execute.call_args_list]


def action_for(args) -> ActionModule:
    action = ActionModule.__new__(ActionModule)
    action._task = mock.Mock(args=args)
    return action
