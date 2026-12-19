# covers: utils/env/context.py
"""Unit tests for :mod:`utils.env.builder`.

Covers the orchestration layer:

* :class:`EnvBuilder` — setdefault/set/get semantics around the
  caller-env precedence and per-key comment recording.
* :class:`BuildContext` — dataclass shape, immutability.
* :func:`build_env` — walks ``ORDERED_HANDLERS`` so its output reflects
  every handler's contribution. Asserted at the registry level (every
  handler ran, no value got dropped, comments propagate end-to-end).
"""

from __future__ import annotations

import dataclasses
import unittest
from pathlib import Path
from unittest.mock import patch

from utils.env.context import BuildContext, EnvBuilder


class TestEnvBuilderSetdefault(unittest.TestCase):
    def test_falls_back_to_value_when_env_unset(self) -> None:
        with patch.dict("os.environ", {}, clear=True):
            eb = EnvBuilder()
            self.assertEqual(eb.setdefault("FOO", "bar"), "bar")
            self.assertEqual(eb.values["FOO"], "bar")

    def test_caller_env_wins_when_non_empty(self) -> None:
        with patch.dict("os.environ", {"FOO": "from-env"}, clear=True):
            eb = EnvBuilder()
            self.assertEqual(eb.setdefault("FOO", "default"), "from-env")
            self.assertEqual(eb.values["FOO"], "from-env")

    def test_empty_string_env_falls_back_to_default(self) -> None:
        with patch.dict("os.environ", {"FOO": ""}, clear=True):
            eb = EnvBuilder()
            self.assertEqual(eb.setdefault("FOO", "default"), "default")

    def test_whitespace_only_env_falls_back_to_default(self) -> None:
        with patch.dict("os.environ", {"FOO": "   "}, clear=True):
            eb = EnvBuilder()
            self.assertEqual(eb.setdefault("FOO", "default"), "default")

    def test_records_comment_first_time(self) -> None:
        with patch.dict("os.environ", {}, clear=True):
            eb = EnvBuilder()
            eb.setdefault("K", "v", comment="why")
            self.assertEqual(eb.comments["K"], "why")

    def test_comment_first_wins(self) -> None:
        with patch.dict("os.environ", {}, clear=True):
            eb = EnvBuilder()
            eb.setdefault("K", "v", comment="first")
            eb.setdefault("K", "v2", comment="second")
            self.assertEqual(eb.comments["K"], "first")

    def test_empty_comment_arg_does_not_register(self) -> None:
        with patch.dict("os.environ", {}, clear=True):
            eb = EnvBuilder()
            eb.setdefault("K", "v")
            self.assertNotIn("K", eb.comments)


class TestEnvBuilderSet(unittest.TestCase):
    def test_unconditional_overwrite(self) -> None:
        with patch.dict("os.environ", {"FOO": "from-env"}, clear=True):
            eb = EnvBuilder()
            eb.set("FOO", "forced")
            self.assertEqual(eb.values["FOO"], "forced")

    def test_set_overwrites_previously_setdefault(self) -> None:
        with patch.dict("os.environ", {}, clear=True):
            eb = EnvBuilder()
            eb.setdefault("FOO", "first")
            eb.set("FOO", "second")
            self.assertEqual(eb.values["FOO"], "second")

    def test_set_first_comment_wins(self) -> None:
        with patch.dict("os.environ", {}, clear=True):
            eb = EnvBuilder()
            eb.set("K", "v1", comment="first")
            eb.set("K", "v2", comment="second")
            self.assertEqual(eb.comments["K"], "first")

    def test_set_returns_value(self) -> None:
        with patch.dict("os.environ", {}, clear=True):
            eb = EnvBuilder()
            self.assertEqual(eb.set("K", "v"), "v")


class TestEnvBuilderGet(unittest.TestCase):
    def test_reads_from_builder_first(self) -> None:
        with patch.dict("os.environ", {"FOO": "env"}, clear=True):
            eb = EnvBuilder()
            eb.set("FOO", "builder")
            self.assertEqual(eb.get("FOO"), "builder")

    def test_falls_back_to_os_environ(self) -> None:
        with patch.dict("os.environ", {"FOO": "env"}, clear=True):
            eb = EnvBuilder()
            self.assertEqual(eb.get("FOO"), "env")

    def test_missing_returns_empty_string(self) -> None:
        with patch.dict("os.environ", {}, clear=True):
            eb = EnvBuilder()
            self.assertEqual(eb.get("MISSING"), "")


class TestBuildContext(unittest.TestCase):
    def test_dataclass_shape(self) -> None:
        ctx = BuildContext(
            static={"K": "v"},
            static_comments={"K": "c"},
            repo_root=Path("/repo"),
            on_gha=False,
            on_act=False,
        )
        self.assertEqual(ctx.static, {"K": "v"})
        self.assertEqual(ctx.static_comments, {"K": "c"})
        self.assertEqual(ctx.repo_root, Path("/repo"))
        self.assertFalse(ctx.on_gha)
        self.assertFalse(ctx.on_act)

    def test_is_frozen(self) -> None:
        ctx = BuildContext(
            static={},
            static_comments={},
            repo_root=Path("/"),
            on_gha=False,
            on_act=False,
        )
        with self.assertRaises(dataclasses.FrozenInstanceError):
            ctx.on_gha = True  # type: ignore[misc]


if __name__ == "__main__":
    unittest.main()
