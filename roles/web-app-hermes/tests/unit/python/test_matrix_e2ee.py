from __future__ import annotations

import subprocess
import tempfile
import unittest
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined, select_autoescape

from plugins.filter.dotenv import dotenv_quote
from utils.cache.files import PROJECT_ROOT, read_text

ROLE = PROJECT_ROOT / "roles" / "web-app-hermes"
SEED_SCRIPT = ROLE / "files" / "shell" / "config-seed.sh"
ROOMS = "!a:example.org,!b:example.org"
STALE = "stale"


def run_seed(
    env_lines: list[str] | None,
    role_env: dict[str, str],
    *,
    expect_success: bool = True,
    fake_mv_failure: bool = False,
) -> tuple[list[str], subprocess.CompletedProcess[str]]:
    """
    Args:
        env_lines: the lines of the persistent ``.env`` before the start.
        role_env: the variables the role hands to the container.

    Returns:
        The lines of the persistent ``.env`` after the hook ran.
    """
    with tempfile.TemporaryDirectory() as folder:
        data = Path(folder)
        if env_lines is not None:
            (data / ".env").write_text("".join(f"{line}\n" for line in env_lines))
        path = data / "bin"
        if fake_mv_failure:
            path.mkdir()
            (path / "mv").write_text("#!/bin/sh\nexit 1\n")
            (path / "mv").chmod(0o755)
        environment = {
            "PATH": f"{path}:/usr/bin:/bin" if fake_mv_failure else "/usr/bin:/bin",
            "HERMES_CONFIG_SEED": str(data / "absent-seed.yaml"),
            "HERMES_CONFIG_TARGET": str(data / "config.yaml"),
            **role_env,
        }
        script = "\n".join(read_text(str(SEED_SCRIPT)).splitlines()[1:])
        done = subprocess.run(
            ["sh", "-c", script],
            env=environment,
            capture_output=True,
            text=True,
            check=False,
        )
        result = read_text(str(data / ".env")).splitlines() if (data / ".env").exists() else []
        if expect_success and done.returncode != 0:
            raise AssertionError(done.stderr)
        return result, done


def value(lines: list[str], name: str) -> str | None:
    """
    Args:
        lines: dotenv lines.
        name: the variable to look up.

    Returns:
        The value without a trailing marker comment, or None when absent.
    """
    for line in lines:
        candidate = line.strip()
        if candidate.startswith("export "):
            candidate = candidate[7:].lstrip()
        if candidate.startswith(name + "="):
            return candidate.split("=", 1)[1].split(" # ", 1)[0]
    return None


def render_env(mode: str, rooms: str) -> dict[str, str]:
    """
    Args:
        mode: the role's ``server.matrix.e2ee_mode``.
        rooms: the comma separated free-response rooms.

    Returns:
        The rendered KEY=VALUE pairs.
    """
    env = Environment(
        loader=FileSystemLoader(str(PROJECT_ROOT)),
        undefined=StrictUndefined,
        autoescape=select_autoescape(),
        keep_trailing_newline=True,
    )

    def lookup(name, *_terms):
        return {"volume": {"target": "/x"}}.get(name, "")

    env.globals["lookup"] = lookup
    env.filters["bool"] = bool
    env.filters["dotenv_quote"] = dotenv_quote
    env.filters["path_join"] = "/".join
    rendered = env.get_template("roles/web-app-hermes/templates/env.j2").render(
        application_id="web-app-hermes",
        HOST_TIMEZONE="UTC",
        HERMES_PORT_INTERNAL=1,
        HERMES_CONFIG_CONTAINER_PATH="/opt/data/config.yaml",
        HERMES_API_SERVER_KEY=STALE,
        HERMES_WEBUI_ENABLED=False,
        HERMES_LITELLM_ENABLED=False,
        HERMES_MCP_SERVERS=[],
        HERMES_MATRIX_E2EE_MODE=mode,
        HERMES_MATRIX_RECOVERY_KEY_OUTPUT_FILE="/opt/data/key.txt",
        HERMES_MATRIX_FREE_RESPONSE_ROOMS=rooms,
    )
    return dict(line.split("=", 1) for line in rendered.splitlines() if "=" in line)


class TestMatrixE2eeSeed(unittest.TestCase):
    def test_a_role_mode_replaces_a_stale_hand_set_line(self) -> None:
        lines, _ = run_seed(
            ["MATRIX_E2EE_MODE=optional"], {"HERMES_MATRIX_E2EE_MODE": "required"}
        )
        self.assertEqual(value(lines, "MATRIX_E2EE_MODE"), "required")
        self.assertEqual(len([x for x in lines if "MATRIX_E2EE_MODE" in x]), 1)

    def test_mode_off_beats_the_legacy_flag(self) -> None:
        lines, _ = run_seed(
            ["MATRIX_ENCRYPTION=true"], {"HERMES_MATRIX_E2EE_MODE": "off"}
        )
        self.assertEqual(value(lines, "MATRIX_E2EE_MODE"), "off")

    def test_auto_keeps_the_legacy_flag_required(self) -> None:
        lines, _ = run_seed(
            ["MATRIX_ENCRYPTION=true"], {"HERMES_MATRIX_E2EE_MODE": "auto"}
        )
        self.assertEqual(value(lines, "MATRIX_E2EE_MODE"), "required")

    def test_auto_without_the_legacy_flag_is_optional(self) -> None:
        lines, _ = run_seed(None, {"HERMES_MATRIX_E2EE_MODE": "auto"})
        self.assertEqual(value(lines, "MATRIX_E2EE_MODE"), "optional")

    def test_auto_leaves_a_hand_set_mode_alone(self) -> None:
        lines, _ = run_seed(
            ["MATRIX_E2EE_MODE=off"], {"HERMES_MATRIX_E2EE_MODE": "auto"}
        )
        self.assertEqual(value(lines, "MATRIX_E2EE_MODE"), "off")

    def test_the_legacy_flag_in_the_container_environment_counts(self) -> None:
        lines, _ = run_seed(
            [], {"HERMES_MATRIX_E2EE_MODE": "auto", "MATRIX_ENCRYPTION": "true"}
        )
        self.assertEqual(value(lines, "MATRIX_E2EE_MODE"), "required")

    def test_rooms_follow_the_role_and_secrets_stay(self) -> None:
        lines, _ = run_seed(
            ["API_SERVER_KEY=keep", "MATRIX_FREE_RESPONSE_ROOMS=!old:example.org"],
            {"HERMES_MATRIX_E2EE_MODE": "off", "MATRIX_FREE_RESPONSE_ROOMS": ROOMS},
        )
        self.assertEqual(value(lines, "MATRIX_FREE_RESPONSE_ROOMS"), ROOMS)
        self.assertEqual(value(lines, "API_SERVER_KEY"), "keep")

    def test_a_managed_room_line_goes_when_the_role_stops_setting_it(self) -> None:
        managed, _ = run_seed(
            [], {"HERMES_MATRIX_E2EE_MODE": "off", "MATRIX_FREE_RESPONSE_ROOMS": ROOMS}
        )
        cleared, _ = run_seed(managed, {"HERMES_MATRIX_E2EE_MODE": "off"})
        self.assertIsNone(value(cleared, "MATRIX_FREE_RESPONSE_ROOMS"))

    def test_a_hand_set_room_line_stays_when_the_role_sets_none(self) -> None:
        lines, _ = run_seed(
            ["MATRIX_FREE_RESPONSE_ROOMS=!mine:example.org"],
            {"HERMES_MATRIX_E2EE_MODE": "off"},
        )
        self.assertEqual(
            value(lines, "MATRIX_FREE_RESPONSE_ROOMS"), "!mine:example.org"
        )

    def test_an_ipv6_room_id_is_written(self) -> None:
        rooms = "!abc:[2001:db8::1]"
        lines, _ = run_seed(
            [], {"HERMES_MATRIX_E2EE_MODE": "off", "MATRIX_FREE_RESPONSE_ROOMS": rooms}
        )
        self.assertEqual(value(lines, "MATRIX_FREE_RESPONSE_ROOMS"), rooms)

    def test_a_hand_set_mode_after_a_managed_mode_stays_in_auto(self) -> None:
        managed, _ = run_seed([], {"HERMES_MATRIX_E2EE_MODE": "auto"})
        managed.append("MATRIX_E2EE_MODE=off")
        lines, _ = run_seed(managed, {"HERMES_MATRIX_E2EE_MODE": "auto"})
        self.assertEqual(value(lines, "MATRIX_E2EE_MODE"), "off")

    def test_single_quoted_legacy_flag_stays_required(self) -> None:
        lines, _ = run_seed(
            ["MATRIX_ENCRYPTION='true'"], {"HERMES_MATRIX_E2EE_MODE": "auto"}
        )
        self.assertEqual(value(lines, "MATRIX_E2EE_MODE"), "required")

    def test_export_prefixed_hand_set_mode_stays_required(self) -> None:
        lines, _ = run_seed(
            ["export MATRIX_E2EE_MODE=required"], {"HERMES_MATRIX_E2EE_MODE": "auto"}
        )
        self.assertEqual(value(lines, "MATRIX_E2EE_MODE"), "required")
        self.assertEqual(
            sum(
                line.lstrip().startswith(
                    ("MATRIX_E2EE_MODE=", "export MATRIX_E2EE_MODE=")
                )
                for line in lines
            ),
            1,
        )

    def test_empty_persistent_legacy_flag_beats_a_true_process_flag(self) -> None:
        lines, _ = run_seed(
            ["MATRIX_ENCRYPTION="],
            {"HERMES_MATRIX_E2EE_MODE": "auto", "MATRIX_ENCRYPTION": "true"},
        )
        self.assertEqual(value(lines, "MATRIX_E2EE_MODE"), "optional")

    def test_persistent_false_beats_a_true_process_flag(self) -> None:
        lines, _ = run_seed(
            ["MATRIX_ENCRYPTION=false"],
            {"HERMES_MATRIX_E2EE_MODE": "auto", "MATRIX_ENCRYPTION": "true"},
        )
        self.assertEqual(value(lines, "MATRIX_E2EE_MODE"), "optional")

    def test_the_rewrite_is_atomic(self) -> None:
        lines, _ = run_seed(["API_SERVER_KEY=keep"], {"HERMES_MATRIX_E2EE_MODE": "off"})
        self.assertEqual(value(lines, "API_SERVER_KEY"), "keep")
        lines, result = run_seed(
            ["API_SERVER_KEY=keep"],
            {"HERMES_MATRIX_E2EE_MODE": "off"},
            expect_success=False,
            fake_mv_failure=True,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(value(lines, "API_SERVER_KEY"), "keep")

    def test_a_value_a_dotenv_line_cannot_carry_is_refused(self) -> None:
        lines, result = run_seed(
            ["MATRIX_FREE_RESPONSE_ROOMS=!mine:example.org"],
            {
                "HERMES_MATRIX_E2EE_MODE": "off",
                "MATRIX_FREE_RESPONSE_ROOMS": "a b\nX=1",
            },
            expect_success=False,
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("refusing to write", result.stderr)
        self.assertEqual(
            value(lines, "MATRIX_FREE_RESPONSE_ROOMS"), "!mine:example.org"
        )
        self.assertIsNone(value(lines, "X"))


class TestMatrixE2eeRole(unittest.TestCase):
    def test_off_still_renders_an_explicit_mode(self) -> None:
        values = render_env("off", "")
        self.assertEqual(values["MATRIX_E2EE_MODE"], '"off"')
        self.assertNotIn("MATRIX_RECOVERY_KEY_OUTPUT_FILE", values)

    def test_auto_leaves_the_mode_to_the_seed_hook(self) -> None:
        values = render_env("auto", "")
        self.assertNotIn("MATRIX_E2EE_MODE", values)
        self.assertEqual(values["HERMES_MATRIX_E2EE_MODE"], '"auto"')

    def test_the_container_gets_the_rooms_for_the_hook(self) -> None:
        self.assertEqual(
            render_env("required", ROOMS)["MATRIX_FREE_RESPONSE_ROOMS"], f'"{ROOMS}"'
        )
