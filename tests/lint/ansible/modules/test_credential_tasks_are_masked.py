"""Lint: a task that carries a credential is masked by itself or by a parent.

At ``-vvv`` Ansible prints every module argument and every result, so a
credential in a command line, a request body, an environment or a fact lands in
the deploy log. A task counts as masked when any of these holds:

* it, or an enclosing ``block``/``rescue``/``always``, sets ``no_log``;
* every file that pulls it in does so through ``include_tasks`` with
  ``apply: {no_log: ...}`` or through ``import_tasks`` with ``no_log``, or sits
  in a masked parent itself (checked transitively);
* the credential only reaches a parameter the module masks on its own, or the
  module masks its values (``mask_values``).

Suppression (see ``docs/contributing/actions/testing/suppression.md``):

* ``# nocheck: credential-masking`` on, or directly above, the task's ``- name:``.
"""

from __future__ import annotations

import re
import unittest
from collections import defaultdict
from pathlib import Path
from typing import ClassVar

from utils.annotations.suppress import is_suppressed_at
from utils.cache.files import iter_project_files_with_content
from utils.cache.yaml import load_yaml_str

from . import PROJECT_ROOT

_RULE = "credential-masking"
_JINJA = re.compile(r"\{\{.*?\}\}|\{%.*?%\}", re.DOTALL)
_SECRET = re.compile(
    r"(?i)\b[a-z0-9_]*(?:password|secret|token|(?:api|app|private)_?key|credentials?"
    r"|_pw|_pwd|_pass|_otp)\b(?!\s*\()"
    r"|secrets\.credentials\."
    r"|login\.data\b"
)
_TRUTHY = re.compile(r"MASK_CREDENTIALS_IN_LOGS|^\s*(?:true|yes|on)\s*$", re.IGNORECASE)
_NAME_LINE = re.compile(r"^\s*-\s+name:\s*(.+?)\s*$")
_BLOCK_KEYS = ("block", "rescue", "always")
_INCLUDE_KEYS = ("include_tasks", "ansible.builtin.include_tasks")
_IMPORT_KEYS = ("import_tasks", "ansible.builtin.import_tasks")
_SILENT_KEYS = frozenset(
    {
        "include_role",
        "import_role",
        "meta",
        "ansible.builtin.include_role",
        "ansible.builtin.import_role",
        "ansible.builtin.meta",
    }
)
_TASK_KEYWORDS = frozenset(
    {
        "name",
        "when",
        "register",
        "until",
        "changed_when",
        "failed_when",
        "no_log",
        "tags",
        "notify",
        "listen",
        "delegate_to",
        "delegate_facts",
        "run_once",
        "retries",
        "delay",
        "loop_control",
        "become",
        "become_user",
        "become_method",
        "ignore_errors",
        "ignore_unreachable",
        "vars",
        "timeout",
        "async",
        "poll",
        "check_mode",
        "diff",
        "throttle",
        "any_errors_fatal",
        "connection",
    }
)
_MODULE_MASKED_PARAMS = frozenset(
    {
        "url_password",
        "login_password",
        "password",
        "api_token",
        "account_api_key",
        "bind_pw",
    }
)
_ENV_WRITER = re.compile(r"(?:^|[._])(?:template|copy|replace|lineinfile|blockinfile)$")
_ENV_FILE = re.compile(r"\.env\b(?!\.)")
_ENV_TEMPLATE = re.compile(r"(?i)(?<![a-z0-9])env\.j2\b")
_ENV_NAME = re.compile(r"(?i)^(?!ansible_env$)(?:\w*_)?env(?:_files?|_paths?)?$")
_QUOTED = re.compile(r"'[^']*'|\"[^\"]*\"")
_IDENTIFIER = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_PATH_ABSOLUTE = re.compile(r"path_absolute['\"]\s*,\s*['\"]([^'\"]+)['\"]")
_ROLE_PATH = re.compile(r"\{\{\s*role_path\s*\}\}/(.+)$")


def _masks(value: object) -> bool:
    return value is not None and value is not False and bool(_TRUTHY.search(str(value)))


def _has_secret(value: object) -> bool:
    return any(_SECRET.search(span) for span in _JINJA.findall(str(value)))


def _jinja_names(value: object) -> list[str]:
    return [
        name
        for span in _JINJA.findall(str(value))
        for name in _IDENTIFIER.findall(_QUOTED.sub("", span))
    ]


def _names_env_file(value: object) -> bool:
    text = str(value)
    return bool(
        _ENV_FILE.search(text)
        or _ENV_TEMPLATE.search(text)
        or any(_ENV_NAME.search(name) for name in _jinja_names(text))
    )


def _keeps_existing_file(args: dict) -> bool:
    content = args.get("content")
    return (
        isinstance(content, str)
        and not _JINJA.search(content)
        and str(args.get("force")).lower() in ("false", "no")
    )


def writes_env_file(task: dict) -> bool:
    """Whether a task writes an env file, whose content ``--diff`` prints.

    Args:
      task: one parsed task mapping without block keys.
    """
    control = task.get("loop_control")
    loop_var = control.get("loop_var", "item") if isinstance(control, dict) else "item"
    loops = [v for k, v in task.items() if k == "loop" or k.startswith("with_")]
    for key, args in task.items():
        if not _ENV_WRITER.search(key) or not isinstance(args, dict):
            continue
        if _keeps_existing_file(args):
            continue
        targets = [args[k] for k in ("dest", "path") if k in args]
        src = args.get("src", "")
        if _ENV_TEMPLATE.search(str(src)) or any(map(_names_env_file, targets)):
            return True
        if any(loop_var in _jinja_names(v) for v in [*targets, src]) and any(
            map(_names_env_file, loops)
        ):
            return True
    return False


def carries_unmasked_secret(task: dict) -> bool:
    """Whether a leaf task prints a credential no module masking hides.

    Args:
      task: one parsed task mapping without block keys.
    """
    if writes_env_file(task):
        return True
    for key, value in task.items():
        if key in _TASK_KEYWORDS:
            continue
        if isinstance(value, dict):
            if _masks(value.get("mask_values")):
                return False
            printed = {k: v for k, v in value.items() if k not in _MODULE_MASKED_PARAMS}
            if _has_secret(printed):
                return True
        elif _has_secret(value):
            return True
    return False


def _include_spec(task: dict) -> tuple[str, object]:
    for key in _INCLUDE_KEYS + _IMPORT_KEYS:
        if key in task:
            return key, task[key]
    return "", None


def _resolve(including: Path, spec: object, known: set[Path]) -> Path | None:
    file = spec.get("file") if isinstance(spec, dict) else spec
    if not isinstance(file, str):
        return None
    role_dir = next(
        (p.parent for p in including.parents if p.name in ("tasks", "handlers")), None
    )
    candidates = []
    absolute = _PATH_ABSOLUTE.search(file)
    role_relative = _ROLE_PATH.search(file)
    if absolute:
        candidates.append(PROJECT_ROOT / absolute.group(1))
    elif role_relative and role_dir:
        candidates.append(role_dir / role_relative.group(1))
    elif "{{" not in file:
        candidates.append(including.parent / file)
        if role_dir:
            candidates.append(role_dir / "tasks" / file)
    for candidate in candidates:
        resolved = candidate.resolve()
        if resolved in known:
            return resolved
    return None


def find_leaks(tasks_by_file: dict[Path, list]) -> list[tuple[Path, str]]:
    """Return ``(file, task name)`` for every credential task no parent masks.

    Args:
      tasks_by_file: parsed task lists keyed by resolved file path.
    """
    known = set(tasks_by_file)
    includers: dict[Path, list[tuple[Path, bool]]] = defaultdict(list)
    leaks: list[tuple[Path, str]] = []

    def walk(path: Path, tasks: object, inherited: bool) -> None:
        for task in tasks if isinstance(tasks, list) else ():
            if not isinstance(task, dict):
                continue
            masked = inherited or _masks(task.get("no_log"))
            if any(key in task for key in _BLOCK_KEYS):
                for key in _BLOCK_KEYS:
                    walk(path, task.get(key), masked)
                continue
            kind, spec = _include_spec(task)
            if kind:
                target = _resolve(path, spec, known)
                if target is not None:
                    apply = spec.get("apply") if isinstance(spec, dict) else None
                    covers = (
                        masked
                        if kind in _IMPORT_KEYS
                        else (
                            inherited
                            or (isinstance(apply, dict) and _masks(apply.get("no_log")))
                        )
                    )
                    includers[target].append((path, covers))
                continue
            if _SILENT_KEYS & task.keys():
                continue
            if not masked and carries_unmasked_secret(task):
                leaks.append((path, str(task.get("name", "<unnamed>"))))

    for path, tasks in tasks_by_file.items():
        walk(path, tasks, False)

    def covered(path: Path, seen: frozenset) -> bool:
        parents = includers.get(path)
        if not parents or path in seen:
            return False
        return all(
            covers or covered(source, seen | {path}) for source, covers in parents
        )

    return [(path, name) for path, name in leaks if not covered(path, frozenset())]


def is_scanned(parts: tuple[str, ...]) -> bool:
    """Whether a project file holds role tasks this lint checks.

    Args:
      parts: the file path's parts relative to the project root.
    """
    return (
        len(parts) >= 3
        and parts[0] == "roles"
        and not parts[1].startswith("test-")
        and parts[2] in ("tasks", "handlers")
    )


def _task_files() -> dict[Path, tuple[list, list[str]]]:
    files = {}
    for path, content in iter_project_files_with_content(extensions=(".yml",)):
        if not is_scanned(Path(path).relative_to(PROJECT_ROOT).parts):
            continue
        data = load_yaml_str(content)
        if isinstance(data, list):
            files[Path(path).resolve()] = (data, content.splitlines())
    return files


def _unquote(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        return value[1:-1]
    return value


def _name_line(lines: list[str], name: str) -> int:
    for number, line in enumerate(lines, start=1):
        match = _NAME_LINE.match(line)
        if match and _unquote(match.group(1)) == name:
            return number
    return 1


def is_suppressed(lines: list[str], name: str) -> bool:
    return is_suppressed_at(lines, _name_line(lines, name), _RULE)


def unmasked_credential_tasks() -> list[str]:
    files = _task_files()
    findings = []
    for path, name in find_leaks({p: data for p, (data, _) in files.items()}):
        lines = files[path][1]
        if is_suppressed(lines, name):
            continue
        number = _name_line(lines, name)
        rel = path.relative_to(PROJECT_ROOT.resolve())
        findings.append(f"{rel}:{number}: {name[:70]}")
    return findings


class TestCredentialTasksAreMasked(unittest.TestCase):
    def test_every_credential_task_is_masked_by_itself_or_a_parent(self) -> None:
        findings = unmasked_credential_tasks()
        self.assertEqual(
            [],
            findings,
            f"task(s) print a credential without no_log ({len(findings)}); set "
            '`no_log: "{{ MASK_CREDENTIALS_IN_LOGS | bool }}"` on the task or a '
            "parent:\n" + "\n".join(f"  - {f}" for f in findings),
        )

    def test_the_scan_reaches_role_task_files(self) -> None:
        self.assertGreater(len(_task_files()), 100)


class TestParentMasking(unittest.TestCase):
    ROOT = PROJECT_ROOT.resolve() / "roles/x/tasks"
    SECRET_TASK: ClassVar[dict] = {
        "name": "leak",
        "ansible.builtin.shell": "run {{ X_PASSWORD }}",
    }

    def _leaks(self, main: list, child: list | None = None) -> list[str]:
        files = {self.ROOT / "main.yml": main}
        if child is not None:
            files[self.ROOT / "child.yml"] = child
        return [name for _, name in find_leaks(files)]

    def test_an_unmasked_credential_task_is_found(self) -> None:
        self.assertEqual(self._leaks([dict(self.SECRET_TASK)]), ["leak"])

    def test_an_enclosing_block_masks(self) -> None:
        block = {
            "no_log": "{{ MASK_CREDENTIALS_IN_LOGS | bool }}",
            "block": [self.SECRET_TASK],
        }
        self.assertEqual(self._leaks([block]), [])

    def test_an_include_apply_masks_the_included_file(self) -> None:
        include = {
            "include_tasks": {
                "file": "child.yml",
                "apply": {"no_log": "{{ MASK_CREDENTIALS_IN_LOGS | bool }}"},
            }
        }
        self.assertEqual(self._leaks([include], [self.SECRET_TASK]), [])

    def test_an_import_with_no_log_masks_the_imported_file(self) -> None:
        imported = {
            "import_tasks": "child.yml",
            "no_log": "{{ MASK_CREDENTIALS_IN_LOGS | bool }}",
        }
        self.assertEqual(self._leaks([imported], [self.SECRET_TASK]), [])

    def test_no_log_on_an_include_itself_does_not_reach_the_included_file(self) -> None:
        include = {
            "include_tasks": "child.yml",
            "no_log": "{{ MASK_CREDENTIALS_IN_LOGS | bool }}",
        }
        self.assertEqual(self._leaks([include], [self.SECRET_TASK]), ["leak"])

    def test_a_parameter_the_module_masks_needs_no_no_log(self) -> None:
        task = {
            "name": "login",
            "uri": {"url": "http://x", "url_password": "{{ X_PASSWORD }}"},
        }
        self.assertEqual(self._leaks([task]), [])

    def test_a_credential_on_stdin_needs_no_log(self) -> None:
        tasks = [
            {
                "name": "module stdin",
                "ansible.builtin.shell": {"cmd": "tool", "stdin": "{{ X_BIND_PW }}"},
            },
            {
                "name": "args stdin",
                "ansible.builtin.shell": "tool",
                "args": {"stdin": "{{ LDAP.BIND_CREDENTIAL }}"},
            },
            {
                "name": "pass suffix",
                "ansible.builtin.shell": {"cmd": "t", "stdin": "{{ X_ADMIN_PASS }}"},
            },
            {
                "name": "otp",
                "ansible.builtin.shell": {"cmd": "t", "stdin": "{{ x_root_otp }}"},
            },
            {
                "name": "login record",
                "ansible.builtin.shell": {"cmd": "t", "stdin": "{{ X_LOGIN.data }}"},
            },
        ]
        self.assertEqual(
            self._leaks(tasks),
            ["module stdin", "args stdin", "pass suffix", "otp", "login record"],
        )

    def test_a_masked_stdin_or_a_bind_pw_the_module_masks_passes(self) -> None:
        tasks = [
            {
                "name": "masked",
                "ansible.builtin.shell": {"cmd": "t", "stdin": "{{ X_BIND_PW }}"},
                "no_log": "{{ MASK_CREDENTIALS_IN_LOGS | bool }}",
            },
            {
                "name": "ldap",
                "community.general.ldap_entry": {
                    "dn": "{{ X_DN }}",
                    "bind_pw": "{{ X_BIND_PW }}",
                },
            },
            {
                "name": "name only",
                "ansible.builtin.shell": {
                    "cmd": "t",
                    "stdin": "{{ X_CREDENTIAL_NAME }} {{ X_PASSWORD_FILE_PATH }}",
                },
            },
        ]
        self.assertEqual(self._leaks(tasks), [])

    def test_a_path_that_only_names_a_secret_is_not_a_credential(self) -> None:
        task = {
            "name": "dir",
            "file": {"path": "{{ DIR_SECRETS }}", "state": "directory"},
        }
        self.assertEqual(self._leaks([task]), [])

    def test_a_template_writing_an_env_file_is_a_credential_task(self) -> None:
        tasks = [
            {
                "name": "env",
                "stack_host_template": {
                    "src": "env.j2",
                    "dest": "{{ lookup('container', application_id, 'files.env') }}",
                },
            },
            {
                "name": "dotenv",
                "template": {"src": "x.j2", "dest": "/opt/app/.env"},
            },
            {
                "name": "masked",
                "template": {"src": "x.j2", "dest": "/opt/app/.env"},
                "no_log": "{{ MASK_CREDENTIALS_IN_LOGS | bool }}",
            },
            {
                "name": "key names",
                "copy": {"content": "A\n", "dest": "/opt/app/.env.keys"},
            },
        ]
        self.assertEqual(self._leaks(tasks), ["env", "dotenv"])

    def test_test_roles_are_left_to_the_no_log_ban(self) -> None:
        self.assertTrue(is_scanned(("roles", "web-app-x", "tasks", "main.yml")))
        self.assertFalse(is_scanned(("roles", "test-e2e-cli", "tasks", "run_one.yml")))


class TestEnvFileWriters(unittest.TestCase):
    FILE = TestParentMasking.ROOT / "env.yml"

    def _leaks(self, tasks: list) -> list[str]:
        return [name for _, name in find_leaks({self.FILE: tasks})]

    def test_a_target_variable_named_like_an_env_file_is_a_credential_task(
        self,
    ) -> None:
        tasks = [
            {
                "name": "db env",
                "stack_host_template": {"src": "x.j2", "dest": "{{ _database_env }}"},
            },
            {
                "name": "env file",
                "template": {"src": "x.j2", "dest": "{{ APP_BOOTSTRAP_ENV_FILE }}"},
            },
            {
                "name": "env path",
                "ansible.builtin.replace": {
                    "path": "{{ APP_ENV_PATH }}",
                    "regexp": "a",
                    "replace": "b",
                },
            },
            {
                "name": "env files",
                "ansible.builtin.lineinfile": {
                    "path": "{{ APP_ENV_FILES[name] }}",
                    "line": "A=1",
                },
            },
        ]
        self.assertEqual(
            self._leaks(tasks), ["db env", "env file", "env path", "env files"]
        )

    def test_an_env_template_source_is_a_credential_task(self) -> None:
        tasks = [
            {
                "name": "dotted",
                "stack_host_template": {"src": "vendor.env.j2", "dest": "{{ A[b] }}"},
            },
            {
                "name": "underscored",
                "template": {"src": "runner/instance_env.j2", "dest": "{{ D }}/x"},
            },
        ]
        self.assertEqual(self._leaks(tasks), ["dotted", "underscored"])

    def test_a_loop_item_target_counts_when_the_loop_names_env_files(self) -> None:
        tasks = [
            {
                "name": "item dest",
                "stack_host_template": {
                    "src": "{{ item.src }}",
                    "dest": "{{ item.dest }}",
                },
                "loop": [{"src": "manager.j2", "dest": "{{ APP_MANAGER_ENV_FILE }}"}],
            },
            {
                "name": "loop var",
                "ansible.builtin.copy": {"src": "a", "dest": "{{ target }}"},
                "with_items": ["/opt/app/.env"],
                "loop_control": {"loop_var": "target"},
            },
            {
                "name": "plain loop",
                "template": {"src": "{{ item }}.j2", "dest": "{{ D }}/{{ item }}"},
                "loop": ["app.conf", "users.yml"],
            },
        ]
        self.assertEqual(self._leaks(tasks), ["item dest", "loop var"])

    def test_lookalike_names_and_untouched_files_are_not_env_writers(self) -> None:
        tasks = [
            {
                "name": "ansible_env",
                "copy": {"src": "a", "dest": "{{ ansible_env.HOME }}/.bashrc"},
            },
            {
                "name": "environment",
                "template": {"src": "environment.yml.j2", "dest": "{{ ENVIRONMENT }}"},
            },
            {
                "name": "env dir",
                "template": {"src": "a.j2", "dest": "{{ APP_ENV_DIR }}/a.conf"},
            },
            {
                "name": "not a writer",
                "ansible.builtin.file": {"path": "{{ APP_ENV_FILE }}", "mode": "0600"},
            },
            {
                "name": "empty placeholder",
                "ansible.builtin.copy": {
                    "content": "",
                    "dest": "/opt/app/upstream.env",
                    "force": False,
                },
            },
        ]
        self.assertEqual(self._leaks(tasks), [])

    def test_an_overwriting_literal_copy_still_counts(self) -> None:
        task = {
            "name": "truncate",
            "ansible.builtin.copy": {"content": "", "dest": "/opt/app/.env"},
        }
        self.assertEqual(self._leaks([task]), ["truncate"])


class TestSuppression(unittest.TestCase):
    NAME = "📦 bench new-site '{{ SITE }}'"

    def test_a_marker_above_the_name_suppresses_the_task(self) -> None:
        lines = [
            "---",
            "- name: other",
            "  shell: y",
            "# nocheck: credential-masking",
            f'- name: "{self.NAME}"',
            "  shell: x",
        ]
        self.assertTrue(is_suppressed(lines, self.NAME))

    def test_a_marker_above_another_task_does_not_suppress(self) -> None:
        lines = [
            "# nocheck: credential-masking",
            "- name: other",
            "  shell: y",
            f'- name: "{self.NAME}"',
            "  shell: x",
        ]
        self.assertFalse(is_suppressed(lines, self.NAME))


if __name__ == "__main__":
    unittest.main()
