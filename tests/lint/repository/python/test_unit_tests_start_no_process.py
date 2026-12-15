from __future__ import annotations

import ast
import re
import tempfile
import unittest
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar

from utils.cache.files import iter_project_files, read_text

from . import PROJECT_ROOT, modules_under, python_modules, write_fixture_tree

if TYPE_CHECKING:
    from collections.abc import Iterable

UNIT = "tests/unit/"
_STARTERS = {
    "subprocess": {
        "run",
        "Popen",
        "call",
        "check_call",
        "check_output",
        "getoutput",
        "getstatusoutput",
    },
    "os": {
        "system",
        "popen",
        "execl",
        "execle",
        "execlp",
        "execlpe",
        "execv",
        "execve",
        "execvp",
        "execvpe",
        "spawnl",
        "spawnle",
        "spawnlp",
        "spawnlpe",
        "spawnv",
        "spawnve",
        "spawnvp",
        "spawnvpe",
        "posix_spawn",
        "posix_spawnp",
        "fork",
        "forkpty",
    },
    "pty": {"spawn", "fork"},
    "asyncio": {"create_subprocess_exec", "create_subprocess_shell"},
}
_FOREIGN = {
    ".php": re.compile(
        r"(?<![>:$\w\\])"
        r"(?:proc_open|shell_exec|passthru|pcntl_exec|popen|exec|system)\s*\("
    ),
    ".rb": re.compile(
        r"\bOpen3\b|\bIO\.popen\b|\bProcess\.spawn\b"
        r"|(?<![.\w])(?:system|spawn|exec)\s*\(|%x[({\[]"
    ),
    ".js": re.compile(r"\bchild_process\b"),
}
# Exception: PHP, Ruby and JavaScript have no integration runner yet. These unit
# tests start a process and move to tests/integration/ in the runner follow-up lane.
WITHOUT_RUNNER = frozenset(
    {
        "tests/unit/javascript/roles/web-app-bluesky/files/login-broker/server.test.js",
        "tests/unit/javascript/roles/web-app-bluesky/files/pds_migrations.test.js",
        "tests/unit/javascript/roles/web-app-gitea/files/playwright/test-workspaces.test.js",
        "tests/unit/javascript/roles/web-app-postmarks/files/patch_site_name.test.js",
        "tests/unit/javascript/roles/web-app-postmarks/files/sso/patch_server.test.js",
        "tests/unit/php/roles/web-app-espocrm/files/seed/ConfigTest.php",
        "tests/unit/php/roles/web-app-espocrm/files/seed/RbacTest.php",
        "tests/unit/php/roles/web-app-joomla/files/ConfigureDbTest.php",
        "tests/unit/php/roles/web-app-joomla/files/LoginMethodsTest.php",
        "tests/unit/php/roles/web-app-joomla/files/ToggleDebugTest.php",
        "tests/unit/php/roles/web-app-lam/files/LoginSearchTest.php",
        "tests/unit/php/roles/web-app-magento/files/rbac/ReconcileAdminUsersTest.php",
        "tests/unit/php/roles/web-app-matomo/files/ConfigConvergeTest.php",
        "tests/unit/php/roles/web-app-matomo/files/ConvergeSuperuserPasswordTest.php",
        "tests/unit/php/roles/web-app-matomo/files/InfinitoRbacLoginTest.php",
        "tests/unit/php/roles/web-app-matomo/files/MintTokenAuthTest.php",
        "tests/unit/php/roles/web-app-matomo/files/RbacReconcileTest.php",
        "tests/unit/php/roles/web-app-matomo/files/TwoFactorRequiredTest.php",
        "tests/unit/php/roles/web-app-mediawiki/files/install/helpers/StripRequireDevTest.php",
        "tests/unit/php/roles/web-app-moodle/files/build/ConfigTest.php",
        "tests/unit/php/roles/web-app-moodle/files/build/local/mfaenforce/classes/ObserverTest.php",
        "tests/unit/php/roles/web-app-moodle/files/provision/AiGatewayTest.php",
        "tests/unit/php/roles/web-app-moodle/files/provision/MfaGraceTest.php",
        "tests/unit/php/roles/web-app-moodle/files/provision/PluginConfigTest.php",
        "tests/unit/php/roles/web-app-moodle/files/provision/RbacTest.php",
        "tests/unit/php/roles/web-app-nextcloud/files/addons/notify_push/websocket/PatchTest.php",
        "tests/unit/php/roles/web-app-nextcloud/files/addons/notify_push/websocket/ProbeTest.php",
        "tests/unit/php/roles/web-app-nextcloud/files/utils/MigrationStateTest.php",
        "tests/unit/php/roles/web-app-shopware/files/shopware_script.php",
        "tests/unit/php/roles/web-app-snipe-it/files/apply/RbacSyncTest.php",
        "tests/unit/php/roles/web-app-snipe-it/files/login_rbac/src/LoginRbacServiceProviderTest.php",
        "tests/unit/php/roles/web-app-snipe-it/files/login_rbac/src/SyncRolesOnLoginTest.php",
        "tests/unit/php/roles/web-app-suitecrm/files/RealignAdminPasswordTest.php",
        "tests/unit/php/roles/web-app-wordpress/files/CoreVersionsTest.php",
        "tests/unit/php/roles/web-app-wordpress/files/ManagedOptionsTest.php",
        "tests/unit/php/roles/web-app-wordpress/files/RealignAdminPasswordTest.php",
        "tests/unit/php/roles/web-app-wordpress/files/SchemaPendingTest.php",
        "tests/unit/php/roles/web-app-wordpress/files/ai_engine/NetworkMcpTest.php",
        "tests/unit/php/roles/web-app-wordpress/files/multisite/SitesTest.php",
        "tests/unit/php/roles/web-app-wordpress/files/mu-plugins/InfinitoAiEngineNetworkTest.php",
        "tests/unit/php/roles/web-app-wordpress/files/mu-plugins/InfinitoManagedOptionsTest.php",
        "tests/unit/php/roles/web-app-wordpress/files/mu-plugins/InfinitoNetworkOriginsTest.php",
        "tests/unit/php/roles/web-app-wordpress/files/mu-plugins/InfinitoOidcRbacMapperMultisiteTest.php",
        "tests/unit/php/roles/web-app-wordpress/files/mu-plugins/InfinitoOidcRbacMapperTest.php",
        "tests/unit/php/roles/web-app-yourls/files/UpgradeDatabaseTest.php",
        "tests/unit/ruby/roles/web-app-bigbluebutton/files/greenlight/ensure_admin_test.rb",
        "tests/unit/ruby/roles/web-app-bigbluebutton/files/greenlight/reconcile_roles_test.rb",
        "tests/unit/ruby/roles/web-app-decidim/files/initializers/same_origin_storage_test.rb",
        "tests/unit/ruby/roles/web-app-discourse/files/apply_settings_test.rb",
        "tests/unit/ruby/roles/web-app-discourse/files/plugins/infinito-rbac-login/plugin_test.rb",
        "tests/unit/ruby/roles/web-app-discourse/files/reconcile_staff_test.rb",
        "tests/unit/ruby/roles/web-app-discourse/files/verify_settings_test.rb",
        "tests/unit/ruby/roles/web-app-gitlab/files/provision_mcp_token_test.rb",
        "tests/unit/ruby/roles/web-app-gitlab/files/reconcile_rbac_test.rb",
        "tests/unit/ruby/roles/web-app-gitlab/files/run_steps_test.rb",
        "tests/unit/ruby/roles/web-app-mastodon/files/00_oidc_http_discovery_test.rb",
        "tests/unit/ruby/roles/web-app-mastodon/files/api_session_skip_test.rb",
        "tests/unit/ruby/roles/web-app-mastodon/files/ensure/sso_identities_test.rb",
        "tests/unit/ruby/roles/web-app-mastodon/files/zz_oidc_role_sync_test.rb",
        "tests/unit/ruby/roles/web-app-nextcloud/files/addons/openproject/ensure_nextcloud_storage_test.rb",
        "tests/unit/ruby/roles/web-app-nextcloud/files/utils/doorkeeper_allow_onion_redirect_test.rb",
        "tests/unit/ruby/roles/web-app-openproject/files/addons/gitlab/ensure_gitlab_webhook_test.rb",
        "tests/unit/ruby/roles/web-app-openproject/files/drain_jobs_test.rb",
        "tests/unit/ruby/roles/web-app-openproject/files/ensure_admin_user_test.rb",
        "tests/unit/ruby/roles/web-app-openproject/files/reconcile_admins_test.rb",
        "tests/unit/ruby/roles/web-app-zammad/files/apply/ldap_source_test.rb",
        "tests/unit/ruby/roles/web-app-zammad/files/apply/login_methods_test.rb",
        "tests/unit/ruby/roles/web-app-zammad/files/apply/oidc_settings_test.rb",
        "tests/unit/ruby/roles/web-app-zammad/files/apply/sso_authorizations_test.rb",
        "tests/unit/ruby/roles/web-app-zammad/templates/zz/network_origins_test.rb",
        "tests/unit/ruby/roles/web-app-zammad/templates/zz/oidc/group_role_mapping_test.rb",
    }
)


def _aliases(tree: ast.Module) -> tuple[dict[str, str], dict[str, str]]:
    """
    Args:
        tree: the parsed module.

    Returns:
        ``(modules, functions)``: local names bound to a process module, and
        local names bound to one of its process-starting functions, each
        mapped to the qualified name.
    """
    modules: dict[str, str] = {}
    functions: dict[str, str] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name in _STARTERS:
                    modules[alias.asname or alias.name] = alias.name
        elif isinstance(node, ast.ImportFrom) and node.module in _STARTERS:
            for alias in node.names:
                if alias.name in _STARTERS[node.module]:
                    functions[alias.asname or alias.name] = (
                        f"{node.module}.{alias.name}"
                    )
    return modules, functions


def _started(
    scope: ast.AST, modules: dict[str, str], functions: dict[str, str]
) -> list[tuple[int, str]]:
    """
    Args:
        scope: the module or function to search.
        modules: what ``_aliases`` found bound to a process module.
        functions: what ``_aliases`` found bound to a process-starting function.

    Returns:
        ``(line, qualified call)`` for every process ``scope`` starts.
    """
    found: list[tuple[int, str]] = []
    for node in ast.walk(scope):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = None
        if isinstance(func, ast.Name) and func.id in functions:
            name = functions[func.id]
        elif (
            isinstance(func, ast.Attribute)
            and isinstance(func.value, ast.Name)
            and func.value.id in modules
            and func.attr in _STARTERS[modules[func.value.id]]
        ):
            name = f"{modules[func.value.id]}.{func.attr}"
        if name:
            found.append((node.lineno, name))
    return found


def python_starts(rel: str, tree: ast.Module) -> list[str]:
    """
    Args:
        rel: path of the module relative to the project root.
        tree: the parsed module.

    Returns:
        ``<rel>:<line> <qualified call>`` for every process the module starts.
    """
    return [f"{rel}:{line} {name}" for line, name in _started(tree, *_aliases(tree))]


def foreign_starts(rel: str, content: str) -> list[str]:
    """
    Args:
        rel: path of a PHP, Ruby or JavaScript file relative to the root.
        content: its text.

    Returns:
        ``<rel>:<line>`` for every line that starts a process.
    """
    pattern = _FOREIGN.get(Path(rel).suffix)
    if pattern is None:
        return []
    return [
        f"{rel}:{number}"
        for number, line in enumerate(content.splitlines(), 1)
        if pattern.search(line)
    ]


def _dotted(rel: str) -> str:
    path = Path(rel)
    parts = (
        path.parent.parts if path.name == "__init__.py" else path.with_suffix("").parts
    )
    return ".".join(parts)


def helper_starts(python: Iterable[tuple[str, ast.Module]]) -> dict[str, set[str]]:
    """
    Args:
        python: ``(path, tree)`` of every Python module.

    Returns:
        The names of the top-level functions that start a process themselves,
        per dotted name of every test module outside ``tests/unit/``.
    """
    found: dict[str, set[str]] = {}
    for rel, tree in python:
        if not rel.startswith("tests/") or rel.startswith(UNIT):
            continue
        aliases = _aliases(tree)
        found[_dotted(rel)] = {
            node.name
            for node in tree.body
            if any(aliases)
            and isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and _started(node, *aliases)
        }
    return found


def _literal(node: ast.expr, names: dict[str, str]) -> str:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        return names.get(node.id, "")
    if isinstance(node, ast.JoinedStr):
        return "".join(
            _literal(
                part.value if isinstance(part, ast.FormattedValue) else part, names
            )
            for part in node.values
        )
    return ""


def _imported(call: ast.expr, names: dict[str, str]) -> str:
    if not isinstance(call, ast.Call) or not call.args:
        return ""
    func = call.func
    name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
    return _literal(call.args[0], names) if name == "import_module" else ""


def _chain(node: ast.expr) -> str:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    return ".".join([node.id, *reversed(parts)]) if isinstance(node, ast.Name) else ""


def _source(rel: str, node: ast.ImportFrom) -> str:
    module = node.module.split(".") if node.module else []
    if not node.level:
        return ".".join(module)
    package = Path(rel).parent.parts
    return ".".join([*package[: len(package) - node.level + 1], *module])


def helper_uses(rel: str, tree: ast.Module, helpers: dict[str, set[str]]) -> list[str]:
    """
    Args:
        rel: path of a unit test module relative to the project root.
        tree: the parsed module.
        helpers: what ``helper_starts`` found for the project.

    Returns:
        ``<rel>:<line> <module>.<function>`` for every process-starting helper
        of another test tree the module imports by name or references
        through an imported module, one level deep.
    """
    names = {
        target.id: node.value.value
        for node in tree.body
        if isinstance(node, ast.Assign)
        and isinstance(node.value, ast.Constant)
        and isinstance(node.value.value, str)
        for target in node.targets
        if isinstance(target, ast.Name)
    }
    modules: dict[str, str] = {}
    found: list[str] = []
    attributes: list[ast.Attribute] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            attributes.append(node)
        elif isinstance(node, ast.Import):
            modules.update(
                {alias.asname: alias.name for alias in node.names if alias.asname}
            )
        elif isinstance(node, ast.ImportFrom):
            source = _source(rel, node)
            for alias in node.names:
                if alias.name in helpers.get(source, ()):
                    found.append(f"{rel}:{node.lineno} {source}.{alias.name}")
                modules[alias.asname or alias.name] = f"{source}.{alias.name}"
        elif isinstance(node, ast.Assign) and (module := _imported(node.value, names)):
            modules.update(
                {
                    target.id: module
                    for target in node.targets
                    if isinstance(target, ast.Name)
                }
            )
    for node in attributes:
        value = node.value
        if isinstance(value, ast.Name):
            module = modules.get(value.id, "")
        elif isinstance(value, ast.Call):
            module = _imported(value, names)
        else:
            module = _chain(value)
        if node.attr in helpers.get(module, ()):
            found.append(f"{rel}:{node.lineno} {module}.{node.attr}")
    return found


def offenders(
    python: Iterable[tuple[str, ast.Module]],
    foreign: Iterable[tuple[str, str]],
    allowed: frozenset[str],
) -> list[str]:
    """
    Args:
        python: ``(path, tree)`` of every Python module.
        foreign: ``(path, text)`` of every PHP, Ruby and JavaScript file.
        allowed: unit test files that may start a process.

    Returns:
        Every process start in a unit test that ``allowed`` does not list,
        and every ``allowed`` entry that starts none.
    """
    found: list[str] = []
    starting: set[str] = set()
    for rel, tree in python:
        if rel.startswith(UNIT):
            hits = python_starts(rel, tree)
            starting.update([rel] if hits else [])
            found.extend(hit for hit in hits if rel not in allowed)
    for rel, content in foreign:
        if rel.startswith(UNIT):
            hits = foreign_starts(rel, content)
            starting.update([rel] if hits else [])
            found.extend(hit for hit in hits if rel not in allowed)
    found.extend(
        f"{rel}: listed in WITHOUT_RUNNER but starts no process"
        for rel in sorted(allowed - starting)
    )
    return found


def _tree(root: Path) -> tuple[list[tuple[str, ast.Module]], list[tuple[str, str]]]:
    python = [(rel, tree) for rel, _, tree in modules_under(root)]
    foreign: list[tuple[str, str]] = []
    for path in sorted(root.rglob("*")):  # nocheck: project-walk
        if path.suffix in _FOREIGN:
            content = path.read_text(encoding="utf-8")  # nocheck: cache-read
            foreign.append((str(path.relative_to(root)), content))
    return python, foreign


def helper_offenders(python: list[tuple[str, ast.Module]]) -> list[str]:
    """
    Args:
        python: ``(path, tree)`` of every Python module.

    Returns:
        What ``helper_uses`` finds in every module under ``tests/unit/``.
    """
    helpers = helper_starts(python)
    return sorted(
        hit
        for rel, tree in python
        if rel.startswith(UNIT)
        for hit in helper_uses(rel, tree, helpers)
    )


class TestUnitTestsStartNoProcess(unittest.TestCase):
    def test_no_unit_test_starts_a_process(self) -> None:
        python = [(rel, tree) for rel, _, tree in python_modules()]
        foreign = [
            (rel, read_text(str(path)))
            for path in iter_project_files(extensions=tuple(_FOREIGN))
            if (rel := str(path).replace(f"{PROJECT_ROOT}/", "")).startswith(UNIT)
        ]
        found = offenders(python, foreign, WITHOUT_RUNNER)
        self.assertEqual(
            found,
            [],
            f"{len(found)} process start(s) in unit tests:\n  "
            + "\n  ".join(sorted(found))
            + "\n\nCall the code in-process, or move the test to the mirrored "
            "path under tests/integration/.",
        )

    def test_no_unit_test_uses_a_process_helper_of_another_test_tree(self) -> None:
        found = helper_offenders([(rel, tree) for rel, _, tree in python_modules()])
        self.assertEqual(
            found,
            [],
            f"{len(found)} unit test(s) use a helper that starts a process:\n  "
            + "\n  ".join(sorted(found))
            + "\n\nMove the test to tests/integration/ beside the helper.",
        )


class TestHelperDetection(unittest.TestCase):
    FILES: ClassVar[dict[str, str]] = {
        "tests/integration/roles/x/test_capture.py": (
            "import subprocess\n"
            "def node(script):\n    return subprocess.run(['node', script])\n"
            "def pure():\n    return 1\n"
        ),
        "tests/integration/roles/x/test_user.py": (
            "from .test_capture import node\nnode('a.js')\n"
        ),
        "tests/unit/python/roles/x/test_from.py": (
            "from tests.integration.roles.x.test_capture import node\n"
        ),
        "tests/unit/python/roles/x/test_alias.py": (
            "import tests.integration.roles.x.test_capture as capture\n"
            "capture.node('a.js')\n"
        ),
        "tests/unit/python/roles/x/test_bridge.py": (
            "import importlib\n_it = 'tests.integration.roles.x'\n"
            "node = importlib.import_module(f'{_it}.test_capture').node\n"
        ),
        "tests/unit/test_climb.py": (
            "from ..integration.roles.x.test_capture import node\n"
        ),
        "tests/unit/python/roles/x/test_pure.py": (
            "from tests.integration.roles.x.test_capture import pure\n"
            "import tests.integration.roles.x.test_capture as capture\n"
            "capture.pure()\n"
        ),
    }

    def test_the_fixture_tree_flags_every_use_of_a_process_helper(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            write_fixture_tree(Path(tmp), self.FILES)
            found = helper_offenders(
                [(rel, tree) for rel, _, tree in modules_under(Path(tmp))]
            )
        helper = "tests.integration.roles.x.test_capture.node"
        self.assertEqual(
            [
                f"tests/unit/python/roles/x/test_alias.py:2 {helper}",
                f"tests/unit/python/roles/x/test_bridge.py:3 {helper}",
                f"tests/unit/python/roles/x/test_from.py:1 {helper}",
                f"tests/unit/test_climb.py:1 {helper}",
            ],
            found,
        )


class TestProcessDetection(unittest.TestCase):
    FILES: ClassVar[dict[str, str]] = {
        "tests/unit/python/roles/x/test_script.py": (
            "import subprocess\nsubprocess.run(['bash', 'script.sh'])\n"
        ),
        "tests/unit/python/roles/x/test_alias.py": (
            "from os import system as sh\nsh('true')\n"
        ),
        "tests/unit/python/roles/x/test_async.py": (
            "import asyncio\nasyncio.create_subprocess_exec('git')\n"
        ),
        "tests/unit/python/roles/x/test_mocked.py": (
            "import subprocess\nfrom unittest import mock\n"
            "done = subprocess.CompletedProcess(['x'], 0)\n"
            "with mock.patch('subprocess.run', return_value=done):\n    pass\n"
        ),
        "tests/unit/python/roles/x/test_local.py": (
            "def run(value):\n    return value\nrun(1)\n"
        ),
        "tests/unit/php/roles/x/ScriptTest.php": (
            "<?php\n$process = proc_open($command, [], $pipes);\n"
        ),
        "tests/unit/php/roles/x/QueryTest.php": "<?php\n$pdo->exec('SELECT 1');\n",
        "tests/unit/ruby/roles/x/script_test.rb": (
            "require 'open3'\nOpen3.capture3('ruby', 'script.rb')\n"
        ),
        "tests/unit/javascript/roles/x/script.test.js": (
            "const { spawnSync } = require('node:child_process');\n"
        ),
        "tests/integration/roles/x/test_script.py": (
            "import subprocess\nsubprocess.run(['bash', 'script.sh'])\n"
        ),
    }

    def _found(self, allowed: frozenset[str]) -> list[str]:
        with tempfile.TemporaryDirectory() as tmp:
            write_fixture_tree(Path(tmp), self.FILES)
            return offenders(*_tree(Path(tmp)), allowed)

    def test_the_fixture_tree_flags_every_process_start_in_unit(self) -> None:
        self.assertEqual(
            [
                "tests/unit/python/roles/x/test_alias.py:2 os.system",
                (
                    "tests/unit/python/roles/x/test_async.py:2 "
                    "asyncio.create_subprocess_exec"
                ),
                "tests/unit/python/roles/x/test_script.py:2 subprocess.run",
                "tests/unit/javascript/roles/x/script.test.js:1",
                "tests/unit/php/roles/x/ScriptTest.php:2",
                "tests/unit/ruby/roles/x/script_test.rb:2",
            ],
            self._found(frozenset()),
        )

    def test_a_listed_foreign_test_is_accepted(self) -> None:
        listed = frozenset({"tests/unit/php/roles/x/ScriptTest.php"})
        self.assertNotIn("tests/unit/php/roles/x/ScriptTest.php:2", self._found(listed))

    def test_a_listed_file_that_starts_nothing_is_flagged(self) -> None:
        listed = frozenset({"tests/unit/php/roles/x/QueryTest.php"})
        self.assertIn(
            "tests/unit/php/roles/x/QueryTest.php: listed in WITHOUT_RUNNER but "
            "starts no process",
            self._found(listed),
        )


if __name__ == "__main__":
    unittest.main()
