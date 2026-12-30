# covers: ** reason: observe recorded it reading the repository as a whole
# nocheck: workflow-references  fixture workflow names, not real files
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from cli.meta.ci.iterate.names import (
    MODULE,
    NAME,
    module_name,
    path_words,
    plugin_names,
    start_symbols,
)
from cli.meta.ci.iterate.symbols import Index, _word
from utils.roles.mapping import ROLE_FILE_TASKS_MAIN, ROLE_FILE_VARS_MAIN

FILTER = """
from utils.mid import VALUE


class FilterModule:
    def filters(self):
        return {"shout": str.upper, "whisper": str.lower}
"""
DYNAMIC = """
class FilterModule:
    def filters(self):
        return dict(make())
"""
TREE = {
    "utils/base.py": "VALUE = 1\n",
    "utils/mid.py": "from utils.base import VALUE\n",
    "utils/rel.py": "from .base import VALUE\n",
    "library/mod.py": "from ansible.module_utils.base import VALUE\n",
    "plugins/filter/shout.py": FILTER,
    "plugins/filter/loud.py": FILTER.replace('"shout"', '"loud"')
    .replace('"whisper"', '"quiet"')
    .replace("from utils.mid import VALUE\n", ""),
    "plugins/filter/dynamic.py": DYNAMIC,
    "plugins/lookup/greet.py": "class LookupModule:\n    pass\n",
    "plugins/lookup/helper.py": "def help():\n    return 1\n",
    f"roles/web-app-a/{ROLE_FILE_TASKS_MAIN}": "- debug:\n    msg: \"{{ 'x' | shout }}\"\n",
    "roles/web-app-b/templates/x.j2": "{{ lookup('greet') }}\n",
    "group_vars/all/10.yml": "GREETING: \"{{ lookup('greet') }}\"\nOTHER: 1\n",
    "group_vars/all/20.yml": "BROKEN: [\n",
    f"roles/web-app-c/{ROLE_FILE_VARS_MAIN}": 'c: "{{ GREETING }}"\n',
    "tests/unit/python/utils/test_base.py": "from utils.base import VALUE\n",
    "tasks/stages/x.yml": "- debug:\n    msg: \"{{ 'y' | loud }}\"\n",
    "cli/meta/tool.py": "import utils.base\n",
    f"roles/web-app-d/{ROLE_FILE_TASKS_MAIN}": "- debug:\n    msg: '{{ BROKEN_READER }}'\n",
    "cli/pkg/__main__.py": "x = 1\n",
    "roles/web-app-e/files/run.sh": "python3 -m cli.pkg\n",
    "scripts/lint/run.sh": "x\n",
    "scripts/lint/caller.sh": 'bash "$DIR/run.sh"\n',
    "scripts/lint/lonely.sh": "x\n",
    "Makefile": (
        "check:\n\tbash scripts/lint/caller.sh\n"
        ".PHONY: iterate-plan\n# Usage: make iterate-plan\n"
        "iterate-plan:\n\tpython3 -m cli.plan\n"
        "compose-deploy:\n\tpython3 -m cli.deploys\n"
        "lint-markdown:\n\tbash scripts/ci/dispatch.sh markdown\n"
        "lint-python:\n\tbash scripts/ci/dispatch.sh python\n"
    ),
    "cli/plan/__main__.py": "x = 1\n",
    "cli/deploys/__main__.py": "x = 1\n",
    "scripts/ci/dispatch.sh": 'bash "scripts/ci/${kind}.sh"\n',
    "scripts/ci/markdown.sh": "x\n",
    "scripts/github/zip/compose_up.sh": "x\n",
    ".github/workflows/up.yml": 'run: bash "scripts/github/zip/${kind}_up.sh"\n',
    "tests/unit/python/cli/test_roles.py": 'ROLE = "web-app-a"\n',
    "tests/unit/python/cli/test_longer_role.py": 'ROLE = "web-app-ab"\n',
    "roles/web-app-a/tests/unit/python/test_own.py": (
        'ROLE = "web-app-a"\nfrom utils.lone import X\n'
    ),
    "roles/web-app-a/tests/lint/python/test_rule.py": 'ROLE = "web-app-a"\n',
    "utils/lone.py": "X = 1\n",
    "scripts/github/step.sh": "x\n",
    "scripts/github/split.sh": "x\n",
    "tests/unit/python/cli/test_split.py": 'P = ROOT / "scripts" / "github" / "split.sh"\n',
    "tests/unit/python/cli/test_other.py": 'N = "split.sh"\n',
    "tests/utils/helper.py": "X = 1\n",
    "tests/utils/middle.py": "from tests.utils.helper import X\n",
    "tests/unit/python/test_uses_helper.py": "from tests.utils.middle import X\n",
    ".github/workflows/x.yml": "run: bash scripts/github/step.sh\n",
}


class _Tree(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        for rel, text in TREE.items():
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        self.index = Index(self.root, sorted(TREE))

    def tearDown(self) -> None:
        self._tmp.cleanup()


class TestModuleName(unittest.TestCase):
    def test_dotted(self) -> None:
        self.assertEqual(module_name("utils/cache/files.py"), "utils.cache.files")

    def test_package_init(self) -> None:
        self.assertEqual(module_name("utils/cache/__init__.py"), "utils.cache")

    def test_role_file_has_no_import_name(self) -> None:
        self.assertEqual(module_name("roles/web-app-a/files/x.py"), "")

    def test_package_main_answers_to_the_package(self) -> None:
        self.assertEqual(
            module_name("cli/meta/ci/validate/__main__.py"), "cli.meta.ci.validate"
        )


class TestStartSymbols(unittest.TestCase):
    def test_main_searches_the_package_and_its_main(self) -> None:
        self.assertEqual(
            start_symbols("cli/pkg/__main__.py"),
            {(MODULE, "cli.pkg"), (MODULE, "cli.pkg.__main__")},
        )

    def test_non_python_file_is_named_by_its_path(self) -> None:
        self.assertEqual(
            start_symbols("scripts/lint/run.sh"), {("path", "scripts/lint/run.sh")}
        )

    def test_path_words_keep_a_directory(self) -> None:
        self.assertEqual(
            path_words("scripts/lint/run.sh"), {"scripts/lint/run.sh", "lint/run.sh"}
        )


class TestPluginNames(unittest.TestCase):
    def test_filter_names_are_the_literal_keys(self) -> None:
        self.assertEqual(plugin_names("f.py", "filter", FILTER), ("shout", "whisper"))

    def test_dynamic_filter_names_are_unreadable(self) -> None:
        self.assertIsNone(plugin_names("f.py", "filter", DYNAMIC))

    def test_lookup_is_its_stem(self) -> None:
        self.assertEqual(
            plugin_names(
                "plugins/lookup/greet.py", "lookup", TREE["plugins/lookup/greet.py"]
            ),
            ("greet",),
        )

    def test_lookup_helper_registers_nothing(self) -> None:
        self.assertEqual(
            plugin_names("plugins/lookup/helper.py", "lookup", "x = 1\n"), ()
        )

    def test_module_is_its_stem(self) -> None:
        self.assertEqual(
            plugin_names("library/copy_batch.py", "module", ""), ("copy_batch",)
        )

    def test_unparsable_filter_is_unreadable(self) -> None:
        self.assertIsNone(plugin_names("f.py", "filter", "class FilterModule(:\n"))


class TestImporters(_Tree):
    def test_absolute_relative_and_module_utils_imports(self) -> None:
        self.assertEqual(
            self.index.importers("utils.base"),
            {
                "utils/mid.py",
                "utils/rel.py",
                "library/mod.py",
                "tests/unit/python/utils/test_base.py",
                "cli/meta/tool.py",
            },
        )


class TestImportSpellings(unittest.TestCase):
    """An importer counts however its import is spelled."""

    def _importers(self, module: str, **files: str) -> set[str]:
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in files.items():
                path = Path(tmp) / "utils" / "pkg" / f"{name}.py"
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(text, encoding="utf-8")
            corpus = [f"utils/pkg/{name}.py" for name in files]
            found = Index(Path(tmp), corpus).importers(module)
        return {Path(rel).stem for rel in found}

    def test_every_spelling_of_the_module_is_found(self) -> None:
        spellings = {
            "plain": "import utils.pkg.base\n",
            "split": "from utils.pkg import base\n",
            "wrapped": "from utils \\\n    .pkg import (\n    base,\n)\n",
            "below": "from utils.pkg.base import x\n",
            "relative": "from . import base\n",
            "tight": "from .base import x\n",
            "continued": "from \\\n  .base import x\n",
            "parent": "from ..pkg import base\n",
            "wide": "from ut\uff49ls.pkg import base\n",
            "shipped": "from ansible.module_utils.pkg.base import x\n",
            "longer": "from utils.pkg.base2 import x\n",
            "sibling": "from .base2 import base\n",
        }
        self.assertEqual(
            set(spellings) - {"longer", "sibling"},
            self._importers("utils.pkg.base", **spellings),
        )


class TestHolding(unittest.TestCase):
    """``holding`` must keep every file a bounded search for a name matches."""

    TEXTS = (
        "utils.cache.yaml",
        "x = (utils.cache.yaml)",
        "utils/cache/yaml",
        "utils.cache.yamls",
        "my_utils.cache.yaml",
        "yaml cache utils",
        "a/b-c.sh",
        "'a' / \"b-c.sh\"",
        "a/${x}.sh",
        "\u00fcutils.cache.yaml",
        "...",
        "",
    )

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.corpus = [f"f{number}.yml" for number in range(len(self.TEXTS))]
        for rel, text in zip(self.corpus, self.TEXTS, strict=True):
            (Path(tmp.name) / rel).write_text(text, encoding="utf-8")
        self.index = Index(Path(tmp.name), self.corpus)

    def test_mentions_equals_a_scan_of_every_file(self) -> None:
        for names in (
            {"utils.cache.yaml"},
            {"utils/cache/yaml", "b-c.sh"},
            {"yaml"},
            {"a"},
            {"..."},
            {"absent"},
            {"absent", "cache"},
        ):
            with self.subTest(names=names):
                pattern = _word(names)
                scanned = {
                    rel: {match.group(0) for match in pattern.finditer(text)}
                    for rel, text in zip(self.corpus, self.TEXTS, strict=True)
                    if pattern.search(text)
                }
                found = self.index.mentions(names)
                self.assertEqual(list(scanned.items()), list(found.items()))

    def test_files_come_in_corpus_order_and_need_every_run_of_a_name(self) -> None:
        self.assertEqual(
            ["f0.yml", "f1.yml", "f2.yml", "f5.yml"],
            self.index.holding(["utils.cache.yaml"]),
        )
        self.assertEqual([], self.index.holding(["utils.absent"]))
        self.assertEqual(self.corpus, self.index.holding(["absent", "..."]))


class TestReach(_Tree):
    def test_module_reaches_role_through_a_filter_and_its_test(self) -> None:
        reach = self.index.reach({(MODULE, "utils.base")})
        self.assertEqual((set(reach.roles), reach.full), ({"web-app-a"}, ""))
        self.assertIn("tests/unit/python/utils/test_base.py", reach.tests)

    def test_lookup_reaches_template_and_group_vars_reader(self) -> None:
        reach = self.index.reach({(NAME, "greet")})
        self.assertEqual(set(reach.roles), {"web-app-b", "web-app-c"})

    def test_global_consumer_widens_to_the_full_set(self) -> None:
        reach = self.index.reach({(NAME, "loud")})
        self.assertIn("tasks/stages/x.yml", reach.full)

    def test_unparsable_group_vars_consumer_widens(self) -> None:
        self.assertIn("does not parse", self.index.reach({(NAME, "BROKEN")}).full)

    def test_unconsumed_name_reaches_nothing(self) -> None:
        reach = self.index.reach({(NAME, "nobody_calls_this")})
        self.assertEqual((reach.roles, reach.tests, reach.full), ({}, set(), ""))

    def test_word_match_does_not_hit_a_longer_name(self) -> None:
        reach = self.index.reach({(NAME, "GREET")})
        self.assertEqual(reach.roles, {})

    def test_python_m_caller_reaches_the_role_of_a_package_main(self) -> None:
        reach = self.index.reach(start_symbols("cli/pkg/__main__.py"))
        self.assertEqual(set(reach.roles), {"web-app-e"})

    def test_sibling_caller_named_by_the_makefile_widens(self) -> None:
        reach = self.index.reach(start_symbols("scripts/lint/run.sh"))
        self.assertIn("Makefile", reach.full)

    def test_workflow_consumer_widens(self) -> None:
        reach = self.index.reach(start_symbols("scripts/github/step.sh"))
        self.assertIn(".github/workflows/x.yml", reach.full)

    def test_test_that_quotes_the_path_segments_consumes_the_script(self) -> None:
        reach = self.index.reach(start_symbols("scripts/github/split.sh"))
        self.assertEqual(
            (reach.tests, reach.full), ({"tests/unit/python/cli/test_split.py"}, "")
        )

    def test_test_helper_reaches_the_tests_importing_it_transitively(self) -> None:
        reach = self.index.reach(start_symbols("tests/utils/helper.py"))
        self.assertEqual(reach.tests, {"tests/unit/python/test_uses_helper.py"})

    def test_negative_control_unnamed_script_reaches_nothing(self) -> None:
        reach = self.index.reach(start_symbols("scripts/lint/lonely.sh"))
        self.assertEqual((reach.roles, reach.full), ({}, ""))


class TestMakefileAndDispatchers(_Tree):
    def test_module_of_a_tooling_target_is_that_target(self) -> None:
        reach = self.index.reach(start_symbols("cli/plan/__main__.py"))
        self.assertEqual((reach.full, reach.targets), ("", {"iterate-plan"}))

    def test_negative_control_module_of_a_deploy_target_widens(self) -> None:
        reach = self.index.reach(start_symbols("cli/deploys/__main__.py"))
        self.assertIn("make compose-deploy", reach.full)

    def test_dispatched_script_reaches_only_the_target_passing_it(self) -> None:
        reach = self.index.reach(start_symbols("scripts/ci/markdown.sh"))
        self.assertEqual(
            (reach.full, reach.targets, reach.tooling),
            ("", {"lint-markdown"}, {"scripts/ci/dispatch.sh"}),
        )

    def test_dispatcher_reaches_every_target_naming_it(self) -> None:
        reach = self.index.reach(start_symbols("scripts/ci/dispatch.sh"))
        self.assertEqual(reach.targets, {"lint-markdown", "lint-python"})

    def test_workflow_interpolating_the_script_widens(self) -> None:
        reach = self.index.reach(start_symbols("scripts/github/zip/compose_up.sh"))
        self.assertIn(".github/workflows/up.yml", reach.full)

    def test_tests_naming_a_role_skip_a_longer_name(self) -> None:
        self.assertEqual(
            self.index.tests_naming("web-app-a"),
            {
                "tests/unit/python/cli/test_roles.py",
                "roles/web-app-a/tests/unit/python/test_own.py",
            },
        )

    def test_a_role_local_test_importing_a_module_redeploys_no_role(self) -> None:
        reach = self.index.reach(start_symbols("utils/lone.py"))
        self.assertEqual(
            (reach.tests, reach.roles),
            ({"roles/web-app-a/tests/unit/python/test_own.py"}, {}),
        )


if __name__ == "__main__":
    unittest.main()
