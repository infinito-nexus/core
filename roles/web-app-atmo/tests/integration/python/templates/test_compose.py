import importlib
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.lint.repository import dockerfile_instructions
from utils.cache.files import read_text

_unit = importlib.import_module(
    "roles.web-app-atmo.tests.unit.python.templates.test_compose"
)
DOCKERFILE = _unit.DOCKERFILE
VARIABLES = _unit.VARIABLES

PACKAGE_MANAGER = "pnpm@10.4.1"
STUBBED = ("git", "node", "npm", "pnpm", "rm")
STUB = Path(__file__).parent / "fixtures" / "tool.sh"
SETTINGS = "apps/web/src/lib/atproto/settings.ts"
UPSTREAM_SIGNUP = "https://selfhosted.social/"
UPSTREAM_SETTINGS = (
    "export const ALLOW_SIGNUP = true;\n"
    "\n"
    "export const SIGNUP_PDS = {\n"
    f"\tproduction: '{UPSTREAM_SIGNUP}',\n"
    "\tdevelopment: 'http://localhost:2583/'\n"
    "};\n"
)
DRIFTED_SETTINGS = (
    UPSTREAM_SETTINGS.replace("ALLOW_SIGNUP = true", "ALLOW_SIGNUP = !dev"),
    UPSTREAM_SETTINGS.replace(UPSTREAM_SIGNUP, "https://bsky.social/"),
)
HOSTS = "apps/web/node_modules/@atcute/oauth-node-client/../oauth-types/dist/schemas/utils.js"
UPSTREAM_HOSTS = (
    "export const isLocalHostname = (hostname) => {\n"
    "    const parts = hostname.split('.');\n"
    "    if (parts.length < 2) {\n"
    "        return true;\n"
    "    }\n"
    "    const tld = parts.at(-1).toLowerCase();\n"
    "    return tld === 'test' || tld === 'local' || tld === 'localhost' || tld === 'invalid' || tld === 'example';\n"
    "};\n"
)
FOOTER = "apps/web/src/lib/components/AppFooter.svelte"
UPSTREAM_FOOTER = '<LegalFooter\n\t{links}\n\tclass="mx-auto"\n/>\n'


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")  # nocheck: cache-read tempdir


def _step(command: str) -> str:
    """
    Args:
        command: a command only the wanted RUN instruction of the Dockerfile
            holds.

    Returns:
        The shell command of that RUN instruction, continuations joined.
    """
    (step,) = [
        arguments
        for keyword, arguments in dockerfile_instructions(read_text(str(DOCKERFILE)))
        if keyword == "RUN" and command in arguments
    ]
    return step


def _build(
    command: str, env: dict[str, str], files: dict[str, str]
) -> tuple[subprocess.CompletedProcess, list[str], dict[str, str]]:
    """Args:
        command: selects the RUN instruction, see ``_step``.
        env: build args and stub switches over the defaults; ``STUB_FAIL``
            names the ``<tool> <subcommand>`` call that exits 1.
        files: WORKDIR-relative files the checkout holds before the step.

    Returns:
        The finished run, every stubbed call in order, and the text of
        ``files`` after the step.
    """
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        bin_dir, workdir, log = root / "bin", root / "app", root / "calls.log"
        bin_dir.mkdir()
        workdir.mkdir()
        log.touch()
        for name in STUBBED:
            (bin_dir / name).symlink_to(STUB)
        for relative, text in files.items():
            (workdir / relative).parent.mkdir(parents=True, exist_ok=True)
            (workdir / relative).write_text(text, encoding="utf-8")
        done = subprocess.run(
            ["bash", "-c", _step(command)],
            cwd=workdir,
            env={
                "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
                "STUB_LOG": str(log),
                "STUB_PACKAGE_MANAGER": PACKAGE_MANAGER,
                "ATMO_REPO_URL": VARIABLES["ATMO_REPO_URL"],
                "ATMO_REF": VARIABLES["ATMO_REF"],
                "ATMO_SIGNUP_PDS": VARIABLES["ATMO_SIGNUP_PDS"],
                **env,
            },
            capture_output=True,
            text=True,
            check=False,
        )
        calls = _read(log).splitlines()
        after = {relative: _read(workdir / relative) for relative in files}
    return done, calls, after


class TestDockerfile(unittest.TestCase):
    def test_the_build_installs_exactly_the_fetched_ref_from_its_lockfile(self):
        done, calls, _after = _build("git fetch", {}, {})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            calls,
            [
                "git init -q .",
                f"git remote add origin {VARIABLES['ATMO_REPO_URL']}",
                f"git fetch -q --depth=1 origin {VARIABLES['ATMO_REF']}",
                "git checkout -q --detach FETCH_HEAD",
                "rm -rf .git",
            ],
        )
        done, calls, _after = _build("pnpm install", {}, {})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            [call for call in calls if not call.startswith("node ")],
            [
                f"npm install -g --no-fund --no-audit {PACKAGE_MANAGER}",
                "pnpm install --frozen-lockfile",
            ],
        )

    def test_negative_control_a_failed_fetch_fails_before_the_checkout(self):
        done, calls, _after = _build("git fetch", {"STUB_FAIL": "git fetch"}, {})
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(
            calls[-1], f"git fetch -q --depth=1 origin {VARIABLES['ATMO_REF']}"
        )

    def test_signup_patch_fails_the_build_when_upstream_drifts(self):
        for drifted in DRIFTED_SETTINGS:
            for pds in (VARIABLES["ATMO_SIGNUP_PDS"], ""):
                with self.subTest(drifted=drifted, pds=pds):
                    done, _calls, after = _build(
                        SETTINGS, {"ATMO_SIGNUP_PDS": pds}, {SETTINGS: drifted}
                    )
                    self.assertNotEqual(done.returncode, 0)
                    self.assertEqual(after[SETTINGS], drifted)

    def test_the_signup_patch_points_signups_at_the_platform_pds(self):
        pds = VARIABLES["ATMO_SIGNUP_PDS"]
        done, _calls, after = _build(SETTINGS, {}, {SETTINGS: UPSTREAM_SETTINGS})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            after[SETTINGS], UPSTREAM_SETTINGS.replace(UPSTREAM_SIGNUP, pds)
        )

    def test_without_a_pds_the_signup_patch_closes_signups(self):
        done, _calls, after = _build(
            SETTINGS, {"ATMO_SIGNUP_PDS": ""}, {SETTINGS: UPSTREAM_SETTINGS}
        )
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            after[SETTINGS],
            UPSTREAM_SETTINGS.replace("ALLOW_SIGNUP = true", "ALLOW_SIGNUP = false"),
        )

    def test_the_oauth_client_accepts_only_the_reserved_tld_of_the_deploy(self):
        for tld, expected in (
            ("test", UPSTREAM_HOSTS.replace("tld === 'test'", "false")),
            ("local", UPSTREAM_HOSTS.replace("tld === 'local'", "false")),
            ("org", UPSTREAM_HOSTS),
        ):
            with self.subTest(tld=tld):
                done, _calls, after = _build(
                    HOSTS, {"ATMO_TLD": tld}, {HOSTS: UPSTREAM_HOSTS}
                )
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(after[HOSTS], expected)

    def test_the_tld_patch_fails_the_build_when_upstream_drifts(self):
        drifted = UPSTREAM_HOSTS.replace("tld === 'test'", "RESERVED.has(tld)")
        done, _calls, after = _build(HOSTS, {"ATMO_TLD": "test"}, {HOSTS: drifted})
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(after[HOSTS], drifted)

    def test_the_footer_links_load_their_pages_from_the_proxy(self):
        done, _calls, after = _build(FOOTER, {}, {FOOTER: UPSTREAM_FOOTER})
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(
            after[FOOTER],
            UPSTREAM_FOOTER.replace(
                "<LegalFooter\n", "<LegalFooter data-sveltekit-reload\n"
            ),
        )

    def test_the_footer_patch_fails_the_build_when_upstream_drifts(self):
        drifted = UPSTREAM_FOOTER.replace("<LegalFooter\n", "<LegalFooter {links}\n")
        done, _calls, after = _build(FOOTER, {}, {FOOTER: drifted})
        self.assertNotEqual(done.returncode, 0)
        self.assertEqual(after[FOOTER], drifted)


if __name__ == "__main__":
    unittest.main()
