# covers: ansible.cfg utils/tests/pytest/compiled_templates.py
"""``utils.tests.pytest.compiled_templates`` never answers with a stale code object."""

from __future__ import annotations

import inspect
import marshal
import sys
import types
import unittest
import unittest.mock

from ansible._internal._templating import _jinja_bits as templating
from ansible.module_utils._internal._ambient_context import AmbientContextBase
from jinja2 import TemplateSyntaxError, pass_context, pass_environment

from utils.tests.pytest import compiled_templates

FORMAT_WITHOUT_REFERENCE_FLAGS = 2


def _plain(value: str) -> str:
    return value


@pass_context
def _with_context(_context: object, value: str) -> str:
    return value


@pass_environment
def _with_environment(_environment: object, value: str) -> str:
    return value


class TestCompiledTemplates(unittest.TestCase):
    def setUp(self) -> None:
        self.anew = type("Anew", (templating.AnsibleEnvironment,), {})
        original = getattr(self.anew.compile, "compile_anew", self.anew.compile)
        self.anew.compile = original
        self.generated: list[str] = []
        spied = self.anew._generate

        def _generate(env, source, *args, **kwargs):
            self.generated.append(str(source))
            return spied(env, source, *args, **kwargs)

        self.once = type("Once", (self.anew,), {"_generate": _generate})
        module = types.SimpleNamespace(
            AnsibleEnvironment=self.once,
            _CompileStateSmugglingCtx=templating._CompileStateSmugglingCtx,
            _TemplateCompileContext=templating._TemplateCompileContext,
            _TemplateConfig=templating._TemplateConfig,
        )
        compiled_templates.install(module)
        self.environment = self.once()
        self.fresh = self.anew()

    def _same(self, source: str, *args, **kwargs) -> bool:
        return self._same_in(self.environment, self.fresh, source, *args, **kwargs)

    def _same_in(self, once, fresh, source: str, *args, **kwargs) -> bool:
        """
        Returns:
            whether the code object came out of the memo, after checking that
            it equals the one a fresh compile returns.
        """
        before = len(self.generated)
        ours = once.compile(source, *args, **kwargs)
        anew = fresh.compile(source, *args, **kwargs)
        self.assertEqual(
            marshal.dumps(anew, FORMAT_WITHOUT_REFERENCE_FLAGS),
            marshal.dumps(ours, FORMAT_WITHOUT_REFERENCE_FLAGS),
        )
        return len(self.generated) == before

    def test_a_repeated_source_is_generated_once(self) -> None:
        source = "{{ a | default('x') | upper }}{% if a is defined %}y{% endif %}"
        self.assertFalse(self._same(source))
        self.assertTrue(self._same(source))
        self.assertTrue(self._same_in(self.once(), self.fresh, source))
        self.assertFalse(self._same(source + " "))

    def test_names_and_deferred_init_are_part_of_the_key(self) -> None:
        source = "{% block b %}{{ a }}{% endblock %}"
        for args in ((), ("n",), ("n", "f"), ("m", "f"), ("n", "f", False, True)):
            with self.subTest(args=args):
                self.assertFalse(self._same(source, *args))
                self.assertTrue(self._same(source, *args))

    def test_every_template_override_is_part_of_the_key(self) -> None:
        source = (
            "#- a\n  {% if x %}\n{{ y }}\n  {% endif %}\n<< z >>\n%% if x\n[% x %]\n"
        )
        overrides = {
            "block_start_string": "[%",
            "block_end_string": "%]",
            "variable_start_string": "<<",
            "variable_end_string": ">>",
            "comment_start_string": "#-",
            "comment_end_string": "-#",
            "line_statement_prefix": "%%!",
            "line_comment_prefix": "#-",
            "trim_blocks": False,
            "lstrip_blocks": True,
            "newline_sequence": "\r\n",
            "keep_trailing_newline": True,
        }
        self.assertEqual(set(templating._TEMPLATE_OVERRIDE_FIELD_NAMES), set(overrides))
        self._same("a")
        paired = {
            "block_start_string": "block_end_string",
            "variable_start_string": "variable_end_string",
        }
        for name, value in overrides.items():
            if name in paired.values():
                continue
            kwargs = {name: value}
            if name in paired:
                kwargs[paired[name]] = overrides[paired[name]]
            if name == "comment_start_string":
                kwargs["comment_end_string"] = "\n"
            once = self.environment.overlay(**kwargs)
            fresh = self.fresh.overlay(**kwargs)
            text = source if name != "comment_start_string" else "#- a\n{{ y }}"
            with self.subTest(override=name):
                if name.startswith(("block", "line_statement")):
                    text = "[% if x %]a[% endif %]{{ y }}\n"
                self._same(text)
                self.assertFalse(self._same_in(once, fresh, text))
                self.assertTrue(self._same_in(once, fresh, text))

    def test_the_switches_ansible_reads_are_part_of_the_key(self) -> None:
        source = r"{{ a | regex_replace('\1', '{{ b }}') }}"
        for escape in (True, False):
            for embedded in (True, False):
                with (
                    self.subTest(escape=escape, embedded=embedded),
                    templating._TemplateCompileContext(escape_backslashes=escape),
                    unittest.mock.patch.object(
                        templating._TemplateConfig, "allow_embedded_templates", embedded
                    ),
                ):
                    self.assertFalse(self._same(source))
                    self.assertTrue(self._same(source))
        self.assertTrue(self._same(source), "no context escapes nothing, like False")

    def test_a_plugin_that_asks_for_another_argument_compiles_anew(self) -> None:
        source = "{{ a | shout }}{{ 1 if a is shouted }}"
        for plugin in (_plain, _with_context, _with_environment):
            for environment in (self.environment, self.fresh):
                environment.filters = {"shout": plugin}
                environment.tests = {"shouted": plugin}
            with self.subTest(plugin=plugin.__name__):
                self.assertFalse(self._same(source))
                self.assertTrue(self._same(source))

    def test_a_plugin_that_vanishes_or_appears_is_noticed(self) -> None:
        for kind, source in (
            ("filters", "{{ a | shout }}"),
            ("tests", "{{ a is shout }}"),
        ):
            with self.subTest(kind=kind):
                setattr(self.environment, kind, {})
                with self.assertRaises(TemplateSyntaxError):
                    self.environment.compile(source)
                setattr(self.environment, kind, {"shout": _plain})
                self.environment.compile(source)
                setattr(self.environment, kind, {})
                with self.assertRaises(TemplateSyntaxError):
                    self.environment.compile(source)

    def test_an_optional_plugin_is_part_of_the_answer(self) -> None:
        source = "{{ (a | shout) if a is defined else b }}"
        for plugins in ({}, {"shout": _with_context}, {"shout": _plain}, {}):
            for environment in (self.environment, self.fresh):
                environment.filters = plugins
            with self.subTest(plugins=plugins):
                self.assertFalse(self._same(source))
                self.assertTrue(self._same(source))

    def test_a_syntax_error_is_raised_every_time(self) -> None:
        for _ in range(2):
            with self.assertRaises(TemplateSyntaxError):
                self.environment.compile("{{ a ")

    def test_what_the_key_cannot_describe_is_never_remembered(self) -> None:
        extended = self.once()
        extended.add_extension("jinja2.ext.do")
        unhashable = self.once()
        unhashable.novel_setting = []
        for source, environment in (
            ("{% autoescape a %}{{ b }}{% endautoescape %}", self.environment),
            ("{% do a.append(1) %}", extended),
            ("{{ b }}", unhashable),
        ):
            with self.subTest(source=source):
                environment.compile(source)
                before = len(self.generated)
                environment.compile(source)
                self.assertEqual(before + 1, len(self.generated))

    def test_an_unknown_setting_joins_the_key(self) -> None:
        self._same("{{ b }}")
        self.environment.novel_setting = "x"
        self.assertFalse(self._same("{{ b }}"))

    def test_a_parsed_tree_and_the_raw_text_bypass_the_memo(self) -> None:
        source = "{{ b }}"
        self._same(source)
        self.assertIsInstance(self.environment.compile(source, raw=True), str)
        before = len(self.generated)
        self.environment.compile(self.environment.parse(source))
        self.assertEqual(before + 1, len(self.generated))

    def test_a_tagged_source_leaves_no_tag_behind(self) -> None:
        tagged = templating.TrustedAsTemplate().tag("{{ b }}")
        self.assertIsNot(type(tagged), str)
        self.assertFalse(self._same(tagged))
        self.assertTrue(self._same("{{ b }}"))


class TestInstallation(unittest.TestCase):
    def test_the_plugin_waits_for_ansible_and_installs_once(self) -> None:
        module = types.SimpleNamespace(AnsibleEnvironment=type("Env", (), {}))
        with (
            unittest.mock.patch.object(compiled_templates, "install") as install,
            unittest.mock.patch.dict(sys.modules),
        ):
            sys.modules.pop(compiled_templates.TEMPLATING, None)
            compiled_templates.pytest_runtest_setup()
            install.assert_not_called()
            sys.modules[compiled_templates.TEMPLATING] = module
            compiled_templates.pytest_runtest_setup()
            install.assert_called_once_with(module)
            module.AnsibleEnvironment.compiled_once = True
            compiled_templates.pytest_runtest_setup()
            install.assert_called_once()

    def test_every_switch_of_this_ansible_was_judged(self) -> None:
        contexts = {
            name
            for name, value in vars(templating).items()
            if isinstance(value, type) and issubclass(value, AmbientContextBase)
        }
        options = {
            name
            for name in vars(templating._TemplateConfig)
            if not name.startswith("_")
        }
        self.assertEqual(
            (
                contexts,
                set(inspect.get_annotations(templating._TemplateCompileContext)),
                options,
            ),
            (
                {
                    "TemplateContext",
                    "_CompileStateSmugglingCtx",
                    "_TemplateCompileContext",
                },
                {"escape_backslashes"},
                {
                    "allow_broken_conditionals",
                    "allow_embedded_templates",
                    "jinja_extensions",
                    "sandbox_mode",
                    "unknown_type_conversion_handler",
                    "unknown_type_encountered_handler",
                    "untrusted_template_handler",
                },
            ),
            "Ansible's switches changed: one its template compiler reads belongs "
            "into the key of utils/tests/pytest/compiled_templates.py",
        )


if __name__ == "__main__":
    unittest.main()
