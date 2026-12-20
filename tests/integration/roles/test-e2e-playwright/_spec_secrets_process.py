from __future__ import annotations

import importlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

fakes = importlib.import_module(
    "tests.unit.python.roles.test-e2e-playwright._spec_secrets_fakes"
)
EXPECTED = fakes.EXPECTED
IMAGE = fakes.IMAGE
MASKER = fakes.MASKER
VALUE = fakes.VALUE
caller_env = fakes.caller_env
container_argv = fakes.container_argv
install = fakes.install
leaks = fakes.leaks
scratch_text = fakes.scratch_text

FAKE_SETUP = "docker.json"
EXEC_DOCKER = """\
import json, os, pathlib, sys
args = sys.argv[1:]
if args[:1] != ["run"]:
    sys.exit(f"Error: No such container: {args[-1]}")
setup = json.loads(pathlib.Path(sys.argv[0]).with_name("docker.json").read_text())
command, image = setup["command"], setup["image"]
os.execvp(command[0], [*command, *args[args.index(image) + 1 :]])
"""
FAKE_RUN = """\
import json, pathlib, sys
value, reports, gone, code = sys.argv[1:5]
if gone:
    pathlib.Path(gone).unlink()
print(f"Call log: - fill({json.dumps(value)}) {value} abc12")
print(f"Error: {value}", file=sys.stderr)
attribute = json.dumps(value)[1:-1]
for char, entity in (("&", "&amp;"), ('"', "&quot;"), ("<", "&lt;"), (">", "&gt;")):
    attribute = attribute.replace(char, entity)
junit = f'<failure message="fill(&quot;{attribute}&quot;)"><![CDATA[{value}]]></failure>'
pathlib.Path(reports, "playwright-junit.xml").write_text(junit)
pathlib.Path(reports, ".masked.1.junit").write_text(junit)
pathlib.Path(reports, "variant-0", "sync").mkdir(parents=True, exist_ok=True)
pathlib.Path(reports, "variant-0", "sync", "old.xml").write_text(value)
sys.exit(int(code))
"""
FAILED_SCRUB = """\
import sys
sys.path.insert(0, sys.argv[1])
import spec_secrets_mask as masker
masker.scrub = lambda reports, masks: 1
sys.exit(masker.main(["spec_secrets_mask.py", "mask", *sys.argv[2:]]))
"""


def exec_tool(
    root: Path, directory: Path, command: list[str]
) -> tuple[list[str], dict[str, str]]:
    """Install a fake ``docker`` whose ``run`` execs a command with the words after the image.

    Args:
        root: the scratch dir holding ``bin``.
        directory: the run directory.
        command: what ``run`` execs; the fake reads it and ``IMAGE`` from
            ``FAKE_SETUP`` next to it, since the masker hands its tool only
            ``container_env``.

    Returns:
        ``container_argv`` and an environment with the fake first on PATH.
    """
    docker = root / "bin" / "docker"
    docker.write_text(f"#!{sys.executable}\n{EXEC_DOCKER}", encoding="utf-8")
    docker.chmod(0o755)
    setup = {"command": command, "image": IMAGE}
    (root / "bin" / FAKE_SETUP).write_text(json.dumps(setup), encoding="utf-8")
    env = caller_env()
    env["PATH"] = f"{root / 'bin'}{os.pathsep}{os.environ['PATH']}"
    return container_argv(root, directory), env


def make_run(helper: Path, rendered: str) -> Path:
    """Create a run directory with the helper and split values into it.

    Args:
        helper: the installed ``spec_secrets.py``.
        rendered: the ``KEY=VALUE`` lines.

    Returns:
        The run directory.
    """
    created = subprocess.run(
        [sys.executable, str(helper), "create"],
        capture_output=True,
        text=True,
        check=True,
    )
    directory = Path(created.stdout.strip())
    (directory / ".rendered").write_text(rendered, encoding="utf-8")
    subprocess.run(
        [sys.executable, str(helper), "split", str(directory)],
        capture_output=True,
        check=True,
    )
    return directory


def masked_run(*replacements, owner_gone: bool = False, code: int) -> list[str]:
    """Run a fake container through ``mask`` and look for the value.

    Args:
        *replacements: changes to the masker or matcher, for a negative control.
        owner_gone: whether the container removes the value's file first.
        code: the exit code of the fake container.

    Returns:
        One message per place the value shows in the output or the published
        reports, per stream or report that lacks its ``EXPECTED`` masked
        text, a link that was followed or published, staged reports left
        behind or the exit code not being the container's.
    """
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        helper = install(root / "bin", root, *replacements)
        directory = make_run(helper, f"LONG_KEY={VALUE}\n")
        reports, staged = root / "reports", directory / "reports"
        staged.mkdir(mode=0o700)
        outside = root / "outside.txt"
        outside.write_text(VALUE)
        (staged / "link.txt").symlink_to(outside)
        fake = [sys.executable, "-c", FAKE_RUN, VALUE, str(staged)]
        fake += [str(directory / "LONG_KEY") if owner_gone else "", str(code)]
        container, env = exec_tool(root, directory, fake)
        masker = [sys.executable, str(root / "bin" / MASKER.name), "mask"]
        result = subprocess.run(
            [*masker, str(directory), str(reports), "--", *container, "--"],
            capture_output=True,
            check=False,
            env=env,
        )
        problems = [] if result.returncode == code else [f"rc {result.returncode}"]
        shown = {
            "stdout": result.stdout.decode(),
            "stderr": result.stderr.decode(),
            "junit": scratch_text(reports / "playwright-junit.xml"),
            "older report": scratch_text(reports / "variant-0" / "sync" / "old.xml"),
        }
        problems += [
            f"{name} shows the value" for name, t in shown.items() if leaks(t, VALUE)
        ]
        problems += [
            f"{name} lacks its expected text"
            for name, text in EXPECTED.items()
            if text not in shown[name]
        ]
        if os.path.lexists(reports / ".masked.1.junit"):
            problems.append("a forged temp file was published")
        if "abc12" not in shown["stdout"]:
            problems.append("unrelated short text was masked")
        if scratch_text(outside) != VALUE or os.path.lexists(reports / "link.txt"):
            problems.append("a link was followed")
        if os.path.lexists(staged):
            problems.append("the staged reports were left behind")
        return problems


def failed_scrub_run(
    *replacements: tuple[str, str],
) -> tuple[int, list[str], bool, int]:
    """Run a passing command that writes a report through ``mask``, its scrub failing.

    Args:
        *replacements: changes to the masker or matcher, for a negative control.

    Returns:
        The masker's exit code, the files published to the reports dir,
        whether the staged reports were left behind and the exit code of the
        ``scrub`` the run's ``always`` section runs after it.
    """
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        helper = install(root / "bin", root, *replacements)
        directory = make_run(helper, f"LONG_KEY={VALUE}\n")
        reports, staged = root / "reports", directory / "reports"
        reports.mkdir()
        patched = [sys.executable, "-c", FAILED_SCRUB, str(root / "bin")]
        write = [
            "sh",
            "-c",
            'echo "<failure/>" > "$0/playwright-junit.xml"',
            str(staged),
        ]
        container, env = exec_tool(root, directory, write)
        result = subprocess.run(
            [*patched, str(directory), str(reports), "--", *container, "--"],
            capture_output=True,
            check=False,
            env=env,
        )
        published = sorted(path.name for path in reports.iterdir())
        left = os.path.lexists(staged)
        masker = [sys.executable, str(root / "bin" / MASKER.name), "scrub"]
        scrub = subprocess.run(
            [*masker, str(directory), str(reports), "true"],
            capture_output=True,
            check=False,
        )
        return result.returncode, published, left, scrub.returncode
