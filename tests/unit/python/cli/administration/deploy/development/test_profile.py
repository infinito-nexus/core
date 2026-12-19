# covers: cli/administration/deploy/development/profile.py utils/env/handlers/infinito/cache/paths.py utils/infra.py
"""Unit tests for Profile."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cli.administration.deploy.development.profile import Profile
from utils.env.handlers.infinito.cache import paths
from utils.infra import OWNER_NAME

_BLANK_CI_ENV = {
    "GITHUB_ACTIONS": "",
    "INFINITO_RUNNING_ON_GITHUB": "",
    "CI": "",
    "INFINITO_INSTANCE": "0",
    "INFINITO_GIT_COMMON_DIR": "",
    "INFINITO_CACHE_STACK": "",
    "INFINITO_GHCR_MIRROR": "",
}


class TestProfileIsCI(unittest.TestCase):
    @patch.dict(os.environ, _BLANK_CI_ENV, clear=False)
    def test_is_ci_false_when_no_signals_set(self) -> None:
        self.assertFalse(Profile().is_ci())

    @patch.dict(os.environ, {**_BLANK_CI_ENV, "GITHUB_ACTIONS": "true"}, clear=False)
    def test_is_ci_true_when_github_actions_signal_set(self) -> None:
        self.assertTrue(Profile().is_ci())

    @patch.dict(
        os.environ, {**_BLANK_CI_ENV, "INFINITO_RUNNING_ON_GITHUB": "true"}, clear=False
    )
    def test_is_ci_true_when_running_on_github_signal_set(self) -> None:
        self.assertTrue(Profile().is_ci())

    @patch.dict(os.environ, {**_BLANK_CI_ENV, "CI": "true"}, clear=False)
    def test_is_ci_true_when_generic_ci_signal_set(self) -> None:
        self.assertTrue(Profile().is_ci())

    @patch.dict(
        os.environ,
        {**_BLANK_CI_ENV, "GITHUB_ACTIONS": "1"},
        clear=False,
    )
    def test_is_ci_false_when_signal_value_is_one(self) -> None:
        self.assertFalse(Profile().is_ci())

    @patch.dict(os.environ, {**_BLANK_CI_ENV, "GITHUB_ACTIONS": "false"}, clear=False)
    def test_is_ci_false_when_signal_value_is_explicit_false(self) -> None:
        self.assertFalse(Profile().is_ci())

    @patch.dict(os.environ, {**_BLANK_CI_ENV, "GITHUB_ACTIONS": "yes"}, clear=False)
    def test_is_ci_false_when_signal_value_is_yes(self) -> None:
        self.assertFalse(Profile().is_ci())


class TestProfileCacheStackEnabled(unittest.TestCase):
    @patch.dict(os.environ, _BLANK_CI_ENV, clear=False)
    def test_active_locally_when_no_ci_signal_set(self) -> None:
        self.assertTrue(Profile().cache_stack_enabled())

    @patch.dict(os.environ, {**_BLANK_CI_ENV, "GITHUB_ACTIONS": "true"}, clear=False)
    def test_inactive_under_github_actions(self) -> None:
        self.assertFalse(Profile().cache_stack_enabled())

    @patch.dict(os.environ, {**_BLANK_CI_ENV, "CI": "true"}, clear=False)
    def test_inactive_under_generic_ci_signal(self) -> None:
        self.assertFalse(Profile().cache_stack_enabled())

    @patch.dict(
        os.environ, {**_BLANK_CI_ENV, "INFINITO_RUNNING_ON_GITHUB": "true"}, clear=False
    )
    def test_defaults_to_the_inverse_of_is_ci(self) -> None:
        p = Profile()
        self.assertEqual(p.cache_stack_enabled(), not p.is_ci())


_ON_CI = {**_BLANK_CI_ENV, "GITHUB_ACTIONS": "true"}


class TestProfileDeclaredCapabilities(unittest.TestCase):
    @patch.dict(os.environ, {**_ON_CI, "INFINITO_CACHE_STACK": "true"}, clear=False)
    def test_declaration_wins_over_the_ci_default(self) -> None:
        p = Profile()
        self.assertTrue(p.is_ci())
        self.assertTrue(p.cache_stack_enabled())

    @patch.dict(os.environ, {**_ON_CI, "INFINITO_CACHE_STACK": "yes"}, clear=False)
    def test_a_non_boolean_declaration_falls_back_to_the_default(self) -> None:
        self.assertFalse(Profile().cache_stack_enabled())

    @patch.dict(os.environ, _ON_CI, clear=False)
    def test_act_gets_no_mirrors_and_keeps_its_docker_root(self) -> None:
        p = Profile()
        self.assertTrue(p.is_ci())
        self.assertFalse(p.runs_on_github())
        self.assertFalse(p.cache_stack_enabled())
        self.assertFalse(p.image_mirror_enabled())
        self.assertFalse(p.docker_root_ephemeral())

    @patch.dict(
        os.environ,
        {**_BLANK_CI_ENV, "INFINITO_RUNNING_ON_GITHUB": "true"},
        clear=False,
    )
    def test_a_real_github_runner_mirrors_and_wipes(self) -> None:
        p = Profile()
        self.assertTrue(p.runs_on_github())
        self.assertFalse(p.cache_stack_enabled())
        self.assertTrue(p.image_mirror_enabled())
        self.assertTrue(p.docker_root_ephemeral())

    @patch.dict(
        os.environ,
        {**_BLANK_CI_ENV, "INFINITO_GHCR_MIRROR": "true"},
        clear=False,
    )
    def test_a_mirror_declaration_changes_nothing_but_the_mirror(self) -> None:
        p = Profile()
        self.assertTrue(p.image_mirror_enabled())
        self.assertFalse(p.runs_on_github())
        self.assertFalse(p.is_ci())
        self.assertTrue(p.cache_stack_enabled())
        self.assertFalse(p.docker_root_ephemeral())

    @patch.dict(
        os.environ,
        {
            **_BLANK_CI_ENV,
            "INFINITO_RUNNING_ON_GITHUB": "true",
            "INFINITO_GHCR_MIRROR": "false",
        },
        clear=False,
    )
    def test_a_declared_false_turns_the_mirror_off_on_github(self) -> None:
        self.assertFalse(Profile().image_mirror_enabled())


class TestProfileInstance(unittest.TestCase):
    @patch.dict(os.environ, {**_BLANK_CI_ENV, "INFINITO_INSTANCE": ""}, clear=False)
    def test_unset_instance_is_primary(self) -> None:
        self.assertEqual(Profile().instance(), 0)

    @patch.dict(os.environ, {**_BLANK_CI_ENV, "INFINITO_INSTANCE": "7"}, clear=False)
    def test_numeric_instance_is_parsed(self) -> None:
        self.assertEqual(Profile().instance(), 7)

    @patch.dict(os.environ, {**_BLANK_CI_ENV, "INFINITO_INSTANCE": " 3 "}, clear=False)
    def test_surrounding_whitespace_is_tolerated(self) -> None:
        self.assertEqual(Profile().instance(), 3)

    @patch.dict(os.environ, {**_BLANK_CI_ENV, "INFINITO_INSTANCE": "abc"}, clear=False)
    def test_garbage_falls_back_to_primary(self) -> None:
        self.assertEqual(Profile().instance(), 0)


class TestProfileHasNoCacheOwner(unittest.TestCase):
    def test_no_checkout_owns_or_shares_a_cache_stack(self) -> None:
        self.assertFalse(hasattr(Profile(), "owns_cache_stack"))
        self.assertFalse(hasattr(Profile(), "shared_cache_network"))

    @patch.dict(os.environ, _BLANK_CI_ENV, clear=False)
    def test_the_infra_owner_marker_keeps_the_infra_runner_on(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            (base / OWNER_NAME).write_text("infinito-infra\n", encoding="utf-8")
            with patch.object(paths, "base", return_value=base):
                self.assertTrue(Profile().cache_stack_enabled())


if __name__ == "__main__":  # pragma: no cover
    unittest.main()
