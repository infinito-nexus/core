from __future__ import annotations

import importlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from utils.cache.files import PROJECT_ROOT, read_text

_pure = importlib.import_module(
    "roles.web-app-semaphore.tests.unit.python.files.provision._fake_provision"
)
_spawner = importlib.import_module(
    "roles.web-app-semaphore.tests.unit.python.files.provision._fake_spawner"
)
CLOUDFLARE_ZONES = _pure.CLOUDFLARE_ZONES
CORE_MODULES = _pure.CORE_MODULES
FAKE_LOCKS = _pure.FAKE_LOCKS
FILES = _pure.FILES
JWT = _pure.JWT
OUTPUTS = _pure.OUTPUTS
PUBLIC_KEY = _pure.PUBLIC_KEY
WORKSPACE = _pure.WORKSPACE
ZONE = _pure.ZONE
FakeDNS = _pure.FakeDNS
FakePlatform = _pure.FakePlatform
FakeSpawner = _spawner.FakeSpawner
default_secrets = _pure.default_secrets
harness_directory = _pure.harness_directory
load = _pure.load
services_catalog = _pure.services_catalog

FAKE_TOFU = """#!{python}
import json, os, pathlib, stat, sys
cwd = pathlib.Path.cwd()
args = sys.argv[1:]
texts = {{
    str(path.relative_to(cwd)): path.read_text()
    for path in sorted(cwd.rglob("*"))
    if path.is_file() and path.suffix in (".json", ".hcl", ".tfbackend", ".crt", ".key")
}}
record = {{"argv": args, "cwd": str(cwd), "env": dict(os.environ), "texts": texts}}
def environ(pid):
    try:
        raw = pathlib.Path(f"/proc/{{pid}}/environ").read_bytes()
    except PermissionError:
        return None
    return dict(e.decode().split("=", 1) for e in raw.split(b"\\0") if e)
requested = pathlib.Path(os.environ["FAKE_TOFU_LOG"] + ".requester")
requester = int(requested.read_text(encoding="utf-8")) if requested.is_file() else 0
ancestors = []
parent = os.getppid()
while parent > 1:
    ancestors.append(parent)
    stat_line = pathlib.Path(f"/proc/{{parent}}/stat").read_bytes()
    parent = int(stat_line.rsplit(b")", 1)[1].split()[1])
runner = environ(requester) if requester else None
record["requester"] = requester
record["ancestors"] = ancestors
record["runner_env"] = None if runner is None else sorted(runner)
for arg in args:
    if arg.startswith("-backend-config="):
        path = pathlib.Path(arg.split("=", 1)[1])
        path = path if path.is_absolute() else cwd / path
        record["backend"] = {{"text": path.read_text(), "mode": stat.S_IMODE(path.stat().st_mode)}}
with open(os.environ["FAKE_TOFU_LOG"], "a") as handle:
    handle.write(json.dumps(record) + "\\n")
plan = json.loads(pathlib.Path(os.environ["FAKE_TOFU_PLAN"]).read_text())
command = args[0] if args else ""
locks = os.environ.get("FAKE_TOFU_LOCKS")
if locks and command in ("apply", "destroy", "force-unlock"):
    import re, urllib.error, urllib.request
    backend = (cwd / "backend.tfbackend").read_text()
    bucket, key = (
        re.search("^" + name + ' = "([^"]*)"$', backend, re.M).group(1)
        for name in ("bucket", "key")
    )
    method = "DELETE" if command == "force-unlock" else "GET"
    try:
        urllib.request.urlopen(
            urllib.request.Request(locks + bucket + "/" + key + ".tflock", method=method)
        )
        held = method == "GET"
    except urllib.error.HTTPError:
        held = False
    if held:
        print("Error acquiring the state lock", file=sys.stderr)
        sys.exit(1)
if command == "state":
    print("\\n".join(plan.get("state", [])))
if command == "output":
    print(json.dumps(plan.get("outputs", {{}})))
if command == "show":
    print(json.dumps(plan.get("show", {{}})))
if command == "destroy" and command != plan.get("fail") and not plan.get("survivors"):
    plan["state"] = []
    pathlib.Path(os.environ["FAKE_TOFU_PLAN"]).write_text(json.dumps(plan))
if command == plan.get("fail"):
    print(plan.get("error", ""), file=sys.stderr)
    sys.exit(1)
"""


class Sandbox:
    """Args:
    flavor: the DNS flavor of the deployment.
    locks: whether the fake tofu refuses apply and destroy while the state's
        ``.tflock`` exists and deletes it on force-unlock, as OpenTofu does
        with ``use_lockfile``.
    """

    def __init__(self, flavor="knot", locks=False):
        self.locks = locks
        self.directory = harness_directory()
        self.core = self.directory / "core" / "roles" / "web-app-semaphore" / "files"
        for part in ("python", "opentofu", "shell"):
            shutil.copytree(
                FILES / part,
                self.core / part,
                ignore=shutil.ignore_patterns("__pycache__"),
            )
        for module in CORE_MODULES:
            (self.directory / "core" / module).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(PROJECT_ROOT / module, self.directory / "core" / module)
        self.checkout = self.directory / "checkout"
        (self.checkout / "provision").mkdir(parents=True)
        self.catalogs = self.directory / "catalogs"
        self.catalogs.mkdir()
        self.write_catalogs(services_catalog())
        self.bin = self.directory / "bin"
        self.bin.mkdir()
        (self.bin / "python3").symlink_to(sys.executable)
        tofu = self.bin / "tofu"
        tofu.write_text(FAKE_TOFU.format(python=sys.executable), encoding="utf-8")
        tofu.chmod(0o755)
        self.tmp = self.directory / "tmp"
        self.tmp.mkdir()
        self.log = self.directory / "tofu.log"
        self.spawner = FakeSpawner(
            load("sandbox.spawner"),
            self.directory / "sandboxes",
            self.tmp,
            tofu,
            self.core / "opentofu" / "tofurc",
            requester=Path(f"{self.log}.requester"),
        )
        self.plan = self.directory / "plan.json"
        self.set_plan({"state": [], "outputs": OUTPUTS})
        self.dns = FakeDNS({})
        self.platform = FakePlatform(default_secrets(self.dns.port), {})
        self.flavor = flavor
        self.spawner.pinned["BAO_ADDR"] = self.platform.origin
        self.spawner.extra |= {
            "FAKE_TOFU_LOG": str(self.log),
            "FAKE_TOFU_PLAN": str(self.plan),
        }
        if locks:
            self.spawner.extra["FAKE_TOFU_LOCKS"] = (
                f"{self.platform.origin}{FAKE_LOCKS}"
            )
        credentials = self.core / "opentofu" / "credentials.json"
        spec = json.loads(read_text(str(credentials)))
        spec["zone"]["api"] = f"{self.platform.origin}{CLOUDFLARE_ZONES}"
        credentials.write_text(json.dumps(spec), encoding="utf-8")

    def reset(self):
        platform = self.platform
        platform.secrets.clear()
        platform.secrets.update(default_secrets(self.dns.port))
        platform.objects.clear()
        platform.zones.clear()
        platform.reads.clear()
        platform.logins.clear()
        platform.children.clear()
        platform.revoked.clear()
        platform.revoke_status = 204
        platform.s3_requests.clear()
        platform.cloudflare_requests.clear()
        platform.cloudflare_answer = None
        self.dns.questions.clear()
        self.write_catalogs(services_catalog())
        self.set_plan({"state": [], "outputs": OUTPUTS})
        self.log.unlink(missing_ok=True)
        for tfvars in (self.checkout / "provision").glob("*.tfvars.json"):
            tfvars.unlink()

    def write_catalogs(self, catalogs):
        for provider, catalog in catalogs.items():
            (self.catalogs / f"{provider}.json").write_text(
                json.dumps(catalog), encoding="utf-8"
            )

    def set_plan(self, plan):
        self.plan.write_text(json.dumps(plan), encoding="utf-8")

    def tfvars(self, values=None, name="SO-2026-1"):
        document = {
            "name": name,
            "flavor": "cloud",
            "size": "demo",
            "region": "default",
            "ssh_public_key": PUBLIC_KEY,
            "dns_label": "app",
        }
        document.update(values or {})
        path = self.checkout / "provision" / f"{name}.tfvars.json"
        path.write_text(json.dumps(document), encoding="utf-8")
        return path

    def environment(self, **overrides):
        env = {
            "PATH": f"{self.bin}:{os.environ['PATH']}",
            "HOME": str(self.directory),
            "TMPDIR": str(self.tmp),
            "SALES_ORDER": "SO-2026",
            "LINE": "1",
            "PROVIDER_TOKEN": "platform",
            "WORKSPACE": WORKSPACE,
            "WORKSPACE_DNS_ZONE": ZONE,
            "WORKSPACE_DNS_ZONE_ID": "" if self.flavor == "knot" else "Z0123456789",
            "WORKSPACE_TARGETS": "192.0.2.10:22,[2001:db8::10]:2222",
            "SEMAPHORE_JWT": JWT,
            "SEMAPHORE_TASK_ID": "987654",
            "BAO_ADDR": self.platform.origin,
            "PROVISION_STATE_ENDPOINT": self.platform.origin,
            "PROVISION_CATALOG_DIR": str(self.catalogs),
            "PROVISION_DNS_FLAVOR": self.flavor,
        }
        env.update(overrides)
        return {name: value for name, value in env.items() if value is not None}

    def run(self, template, *arguments, **overrides):
        """Args:
            template: the kind of the template whose script runs: ``unlock``,
                ``dns``, ``zone``, or ``provision-<provider>`` and
                ``destroy-<provider>``, whose script takes the provider as
                its locked first argument, as ``workspace apply`` sets it.
            arguments: extra arguments, which every script refuses.
            overrides: environment values to set, None to drop one.

        Returns:
            The finished process; :meth:`calls` then holds its calls only.
        """
        script, _, provider = template.partition("-")
        locked = [provider] if provider else []
        self.log.unlink(missing_ok=True)
        return subprocess.run(
            [
                "bash",
                str(self.core / "shell" / "repository" / f"{script}.sh"),
                *locked,
                *arguments,
            ],
            cwd=self.checkout,
            env=self.environment(**overrides),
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

    def commands(self):
        return [call["argv"][0] for call in self.calls()]

    def close(self):
        self.spawner.close()
        self.platform.stop()
        self.dns.stop()
        shutil.rmtree(self.directory, ignore_errors=True)
