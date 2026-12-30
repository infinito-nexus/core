from __future__ import annotations

import hashlib
import io
import json
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

ROLE_DIR = PROJECT_ROOT / "roles" / "web-app-semaphore"
OPENTOFU = ROLE_DIR / "files" / "opentofu"
BUILD = ROLE_DIR / "files" / "shell" / "opentofu" / "build.sh"
FLAVORS = ("knot", "route53", "cloudflare")
SKIP_DOWNLOAD = '  if mirror_holds_lock "$1"; then\n'
HELD_DIRECTORY = '"${MIRROR}/${address}/${version}/${PLATFORM}"'
EXTRA_PROVIDER = "registry.opentofu.org/example/extra"
MIRROR_LINE = re.compile(r'^(\s*path\s*=\s*)"[^"]+"(\s*)$', re.MULTILINE)
FAKE_UNZIP = """#!{python}
import sys, zipfile
quiet, archive, into, target = sys.argv[1:]
if (quiet, into) != ("-q", "-d"):
    sys.exit(f"unzip stand-in: unexpected {{sys.argv[1:]}}")
with zipfile.ZipFile(archive) as packed:
    packed.extractall(target)
"""
FAKE_TOFU = """#!{python}
import json, os, pathlib, re, sys, zipfile
args = sys.argv[1:]
cwd = pathlib.Path.cwd()
if args and args[0].startswith("-chdir="):
    cwd = pathlib.Path(args.pop(0).split("=", 1)[1])
command = args[0] if args else ""
if command == "version":
    print("OpenTofu v{version}")
    sys.exit(0)
def text(name):
    path = cwd / name
    return path.read_text() if path.is_file() else None
lock = text(".terraform.lock.hcl") or ""
providers = re.findall(r'^provider "([^"]+)"', lock, re.MULTILINE)
cli_config = pathlib.Path(os.environ.get("TF_CLI_CONFIG_FILE", ""))
record = {{
    "argv": args,
    "main": text("main.tf.json"),
    "cli_config": os.environ.get("TF_CLI_CONFIG_FILE"),
    "cli_config_text": cli_config.read_text() if cli_config.is_file() else None,
    "dns": text("modules/dns/main.tf.json"),
    "workspace": text("workspace.json"),
    "catalog": text("catalog.json"),
}}
with open(os.environ["FAKE_TOFU_LOG"], "a") as handle:
    handle.write(json.dumps(record) + "\\n")
manifest = cwd / ".terraform" / "modules" / "modules.json"
if command in ("get", "init"):
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text("{{}}")
modules = json.loads(record["main"] or "{{}}").get("module", {{}})
if command in ("providers", "validate") and modules and not manifest.is_file():
    print("Error: Module not installed", file=sys.stderr)
    sys.exit(1)
if command == "validate":
    for name in re.findall(r'file\\(\\\\"\\$\\{{path\\.module\\}}/([\\w.-]+)', record["dns"] or ""):
        if not (cwd / "modules" / "dns" / name).is_file():
            print(f'no file exists at "modules/dns/{{name}}"', file=sys.stderr)
            sys.exit(1)
def required(directory):
    found = {{}}
    for path in directory.glob("*.tf.json"):
        block = json.loads(path.read_text()).get("terraform", {{}})
        for spec in block.get("required_providers", {{}}).values():
            found["registry.opentofu.org/" + spec["source"]] = spec.get("version")
    return found
def locked():
    pins, current = {{}}, None
    for line in lock.splitlines():
        if line.startswith('provider "'):
            current = line.split('"')[1]
        elif current and line.strip().startswith("version"):
            pins[current] = line.split('"')[1]
            current = None
    return pins
if args[:2] == ["providers", "mirror"]:
    platform = next(a.split("=", 1)[1] for a in args if a.startswith("-platform="))
    out, pins = pathlib.Path(args[-1]), locked()
    wanted = required(cwd)
    for spec in modules.values():
        wanted |= required(cwd / spec["source"])
    for provider in sorted(wanted):
        if provider not in pins:
            print(f"Failed to find {{provider}} in the lock file", file=sys.stderr)
            sys.exit(1)
        kind, version = provider.rsplit("/", 1)[1], pins[provider]
        (out / provider).mkdir(parents=True, exist_ok=True)
        name = f"terraform-provider-{{kind}}_{{version}}_{{platform}}.zip"
        with zipfile.ZipFile(out / provider / name, "w") as archive:
            archive.writestr(f"terraform-provider-{{kind}}_v{{version}}_x5", f"{{provider}} {{version}} {{platform}}")
        (out / provider / f"{{version}}.json").write_text("{{}}")
        (out / provider / "index.json").write_text("{{}}")
        with open(os.environ["FAKE_TOFU_LOG"] + ".downloads", "a") as handle:
            handle.write(f"{{provider}} {{version}} {{platform}}\\n")
if args[:2] == ["providers", "lock"]:
    pins, wanted, written = locked(), required(cwd), []
    for provider, version in sorted(wanted.items()):
        if pins.get(provider, version) != version:
            print(f"locked provider {{provider}} {{pins[provider]}} does not match configured version constraint {{version}}", file=sys.stderr)
            sys.exit(1)
        written += ['provider "' + provider + '" {{', '  version     = "' + version + '"', "}}"]
    (cwd / ".terraform.lock.hcl").write_text("\\n".join(written) + "\\n")
if command == "init":
    config = pathlib.Path(os.environ["TF_CLI_CONFIG_FILE"]).read_text()
    mirror = pathlib.Path(re.search(r'path\\s*=\\s*"([^"]+)"', config).group(1))
    for provider in providers:
        if not (mirror / provider).is_dir():
            print(f"provider {{provider}} is not in the mirror", file=sys.stderr)
            sys.exit(1)
"""
FAKE_APPIMAGE = Path(__file__).parent / "fixtures" / "appimage.sh"


class Build:
    """Args:
    version: the version the fake ``tofu version`` reports.
    """

    def __init__(self, version):
        self.directory = Path(tempfile.mkdtemp(prefix="opentofu-build-test-"))
        self.opentofu = self.directory / "opentofu"
        shutil.copytree(OPENTOFU, self.opentofu)
        self.mirror = self.directory / "mirror"
        tofurc = self.opentofu / "tofurc"
        tofurc.write_text(
            MIRROR_LINE.sub(
                rf'\g<1>"{self.mirror}"\g<2>', read_text(str(OPENTOFU / "tofurc"))
            ),
            encoding="utf-8",
        )
        self.bin = self.directory / "bin"
        self.bin.mkdir()
        tofu = self.bin / "tofu"
        tofu.write_text(
            FAKE_TOFU.format(python=sys.executable, version=version), encoding="utf-8"
        )
        tofu.chmod(0o755)
        unzip = self.bin / "unzip"
        unzip.write_text(FAKE_UNZIP.format(python=sys.executable), encoding="utf-8")
        unzip.chmod(0o755)
        self.log = self.directory / "tofu.log"
        self.script = BUILD

    def run(self, *arguments):
        """Args:
            arguments: the ``build.sh`` command and its arguments.

        Returns:
            The finished process; :meth:`calls` then holds its calls only.
        """
        self.log.unlink(missing_ok=True)
        self.log.with_name(self.log.name + ".downloads").unlink(missing_ok=True)
        return subprocess.run(
            ["bash", str(self.script), *arguments],
            env={
                "PATH": f"{self.bin}:/usr/bin:/bin",
                "HOME": str(self.directory),
                "TMPDIR": str(self.directory),
                "FAKE_TOFU_LOG": str(self.log),
                "TF_CLI_CONFIG_FILE": "/planted/tofurc",
            },
            capture_output=True,
            text=True,
            check=False,
            timeout=120,
        )

    def calls(self):
        if not self.log.is_file():
            return []
        lines = self.log.read_text().splitlines()  # nocheck: cache-read  stub call log
        return [json.loads(line) for line in lines]

    def downloads(self):
        """Returns:
        One ``provider version platform`` line per package the last run fetched.
        """
        path = self.log.with_name(self.log.name + ".downloads")
        if not path.is_file():
            return []
        return path.read_text().splitlines()  # nocheck: cache-read  stub download log

    def mirrored(self):
        """Returns:
        ``{path relative to the mirror: content}`` of every file in the mirror.
        """
        found = {}
        walk = self.mirror.rglob("*")  # nocheck: project-walk  tempdir stub
        for path in sorted(walk):
            if path.is_file():
                data = path.read_bytes()  # nocheck: cache-read  stub mirror files
                found[str(path.relative_to(self.mirror))] = data
        return found

    def archive(self, script, member="tofu"):
        """Args:
            script: the text of the binary inside the archive.
            member: the path of that binary inside the archive.

        Returns:
            ``(path, sha256)`` of a release-shaped ``tar.gz``.
        """
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
            data = script.encode()
            info = tarfile.TarInfo(member)
            info.size, info.mode = len(data), 0o755
            archive.addfile(info, io.BytesIO(data))
            readme = tarfile.TarInfo("README.md")
            archive.addfile(readme, io.BytesIO(b""))
        path = self.directory / f"{Path(member).name}.tar.gz"
        path.write_bytes(buffer.getvalue())
        return path, hashlib.sha256(buffer.getvalue()).hexdigest()

    def prefix(self):
        """Returns:
        A ``/usr/local`` stand-in whose ``bin`` exists and holds nothing.
        """
        prefix = self.directory / "usr-local"
        (prefix / "bin").mkdir(parents=True, exist_ok=True)
        return prefix

    def appimage(self, name, script):
        """Args:
            name: the binary the AppImage carries in ``usr/bin``.
            script: the text of that binary.

        Returns:
            ``(path, sha256)`` of an AppImage that extracts like a release.
        """
        text = f"{read_text(str(FAKE_APPIMAGE))}{name}\n{script}"
        path = self.directory / f"{name}.AppImage"
        path.write_text(text, encoding="utf-8")
        return path, hashlib.sha256(text.encode()).hexdigest()

    def close(self):
        shutil.rmtree(self.directory, ignore_errors=True)


def plant_flavor_provider(opentofu, provider):
    """Args:
    opentofu: a copy of the ``files/opentofu`` tree.
    provider: ``registry.opentofu.org/<namespace>/<type>`` the ``route53`` module alone requires.
    """
    module = opentofu / "modules" / "dns-route53" / "main.tf.json"
    config = json.loads(read_text(str(module)))
    source = provider.split("/", 1)[1]
    config["terraform"]["required_providers"]["extra"] = {"source": source}
    module.write_text(json.dumps(config), encoding="utf-8")
    for root in [*(opentofu / "roots").iterdir(), opentofu / "records"]:
        with (root / ".terraform.lock.hcl").open("a", encoding="utf-8") as lock:
            lock.write(f'\nprovider "{provider}" {{\n  version     = "1.0.0"\n}}\n')


def roots():
    """Returns:
    ``{main.tf.json text: root name}`` of every root the build validates.
    """
    paths = [*(OPENTOFU / "roots").iterdir(), OPENTOFU / "records", OPENTOFU / "zone"]
    return {read_text(str(path / "main.tf.json")): path.name for path in paths}
