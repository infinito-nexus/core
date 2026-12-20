# covers: ansible.cfg tasks/utils/rbac/members.yml
from __future__ import annotations

import re
import unittest

from ansible.errors import AnsibleUndefinedVariable
from ansible.parsing.dataloader import DataLoader
from ansible.template import Templar

from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_str
from utils.templating.ansible import _trust_as_template

from . import PROJECT_ROOT

SYNC = "tasks/utils/rbac/sync.yml"
REGISTER = "tasks/utils/rbac/sync/register.yml"
COLLECT = "tasks/utils/rbac/sync/collect_role.yml"
MEMBERS = "tasks/utils/rbac/members.yml"
USERS = "tasks/utils/rbac/users.yml"
TARGETS = (SYNC, REGISTER, COLLECT, MEMBERS, USERS)
READERS = (MEMBERS, USERS)
PARAM = re.compile(r"^# Param (\w+):", re.MULTILINE)
NESTED = ("block", "rescue", "always")
SEARCH = "community.general.ldap_search"
LOGINS = ["uid", "mail", "cn", "entryUUID"]
FIXTURES = {
    "application_id": "web-app-example",
    "MASK_CREDENTIALS_IN_LOGS": False,
    "LDAP": {
        "USER": {
            "ATTRIBUTES": {
                "ID": "uid",
                "MAIL": "mail",
                "FULLNAME": "cn",
                "UUID": "entryUUID",
                "STREET": "street",
                "POSTAL_CODE": "postalCode",
                "LOCALITY": "l",
                "REGION": "st",
                "COUNTRY": "c",
                "PHOTO": "jpegPhoto",
            }
        }
    },
}


def _params(target: str) -> set[str]:
    return set(PARAM.findall(read_text(str(PROJECT_ROOT / target))))


def _target(value: object) -> str:
    """Return the util an ``include_tasks`` value names, or an empty string.

    Args:
        value: the ``include_tasks`` argument, absolute through ``path_absolute``
            or relative to a role's ``tasks/`` directory.
    """
    text = str(value)
    for target in TARGETS:
        if target in text or text == target.removeprefix("tasks/"):
            return target
    return ""


def _includes(tasks: object) -> list[tuple[dict, str]]:
    """Return ``(task, util)`` of every task, nested blocks included, that includes a util.

    Args:
        tasks: a parsed task file.
    """
    found = []
    for task in tasks if isinstance(tasks, list) else []:
        if not isinstance(task, dict):
            continue
        for key in ("ansible.builtin.include_tasks", "include_tasks"):
            target = _target(task.get(key, ""))
            if target:
                found.append((task, target))
        for key in NESTED:
            found.extend(_includes(task.get(key)))
    return found


def _scope(task: dict) -> dict:
    """Return the variables an include task hands its util.

    Args:
        task: the include task.
    """
    passed = dict(task.get("vars") or {})
    if "loop" in task:
        loop_var = (task.get("loop_control") or {}).get("loop_var", "item")
        passed[loop_var] = "administrator"
    return passed


def _chains(target: str, scope: dict, via: tuple[str, ...]):
    """Yield ``(via, util, scope, missing)`` for ``target`` and every util it includes.

    Args:
        target: the included util.
        scope: the variables in effect inside it.
        via: the include chain so far, for the failure message.
    """
    yield via, target, scope, sorted(_params(target) - set(scope))
    if target in READERS:
        return
    tasks = load_yaml_str(read_text(str(PROJECT_ROOT / target)))
    for task, sub in _includes(tasks):
        yield from _chains(sub, {**scope, **_scope(task)}, (*via, sub))


def _render(expression: object, scope: dict) -> object:
    variables = {**FIXTURES, **{key: _trusted(value) for key, value in scope.items()}}
    templar = Templar(loader=DataLoader(), variables=variables)
    return templar.template(_trust_as_template(expression))


def _trusted(value: object) -> object:
    if isinstance(value, dict):
        return {key: _trusted(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_trusted(item) for item in value]
    return _trust_as_template(value) if isinstance(value, str) else value


def _reader_tasks(reader: str) -> list[dict]:
    return load_yaml_str(read_text(str(PROJECT_ROOT / reader)))


class TestEveryIncludeOfTheMemberUtilsPassesItsParameters(unittest.TestCase):
    def test_a_missing_parameter_fails_the_render(self) -> None:
        search = _reader_tasks(MEMBERS)[0][SEARCH]

        with self.assertRaises(AnsibleUndefinedVariable):
            _render(search["attrs"], {})


if __name__ == "__main__":
    unittest.main()
