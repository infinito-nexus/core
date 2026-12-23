# covers: roles/web-svc-collabora/** tests/unit/*/roles/web-svc-collabora/**
from __future__ import annotations

import ast
import copy
import unittest
from typing import NamedTuple

from ansible.plugins.filter.core import FilterModule as CoreFilters
from ansible.plugins.filter.mathstuff import FilterModule as MathFilters
from jinja2 import DictLoader, Environment, StrictUndefined, select_autoescape

from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any, load_yaml_str
from utils.roles.mapping import (
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_TEMPL_COMPOSE,
    ROLE_FILE_VARS_MAIN,
)

ROLE = PROJECT_ROOT / "roles" / "web-svc-collabora"
COMPOSE = read_text(str(ROLE / ROLE_FILE_TEMPL_COMPOSE))
VARS = load_yaml_any(str(ROLE / ROLE_FILE_VARS_MAIN))
SERVICES = load_yaml_any(str(ROLE / ROLE_FILE_META_SERVICES))
STAGE = load_yaml_any(str(ROLE / "tasks" / "utils" / "stack" / "stage.yml"))[0]
SYSCTL = next(
    task["ansible.builtin.command"]["argv"]
    for task in STAGE["block"]
    if "ansible.builtin.command" in task
)
DOWNLOAD = next(
    task["get_url_retry"] for task in STAGE["block"] if "get_url_retry" in task
)
NO_NEW_PRIVILEGES = "no-new-privileges:true"
HELPER = {"CHOWN", "FOWNER", "SYS_CHROOT"}
DOCKER_CAPABILITIES = {
    "AUDIT_WRITE",
    "CHOWN",
    "DAC_OVERRIDE",
    "FOWNER",
    "FSETID",
    "KILL",
    "MKNOD",
    "NET_BIND_SERVICE",
    "NET_RAW",
    "SETFCAP",
    "SETGID",
    "SETPCAP",
    "SETUID",
    "SYS_CHROOT",
}

_INCLUDES = {
    "roles/sys-svc-compose/templates/base.yml.j2": "services:",
    "roles/sys-svc-container/templates/base.yml.j2": "",
}


class Host(NamedTuple):
    apparmor: bool
    grants_userns: bool
    kernel: dict[str, int]


PLAIN = Host(
    apparmor=False,
    grants_userns=True,
    kernel={"user.max_user_namespaces": 64266},
)
APPARMOR = Host(
    apparmor=True,
    grants_userns=True,
    kernel={
        "kernel.apparmor_restrict_unprivileged_userns": 0,
        "kernel.unprivileged_userns_clone": 1,
        "user.max_user_namespaces": 19555,
    },
)
UBUNTU = APPARMOR._replace(
    grants_userns=False,
    kernel=APPARMOR.kernel | {"kernel.apparmor_restrict_unprivileged_userns": 1},
)
NO_CLONE = APPARMOR._replace(
    grants_userns=False,
    kernel=APPARMOR.kernel | {"kernel.unprivileged_userns_clone": 0},
)
NO_USERNS = Host(
    apparmor=False,
    grants_userns=False,
    kernel={"user.max_user_namespaces": 0},
)


def rendered(source: str, known: dict) -> str:
    """Args:
    source: Jinja text that uses Ansible's filters; a backslash in it
        stands for itself, as in Ansible.
    known: the variables it may name.
    """
    literal = source.replace("\\", "\\\\")
    environment = Environment(
        loader=DictLoader({**_INCLUDES, "main": literal}),
        undefined=StrictUndefined,
        autoescape=select_autoescape(default_for_string=False),
    )
    environment.filters.update(CoreFilters().filters())
    environment.filters.update(MathFilters().filters())
    return environment.get_template("main").render(known)


def role_variables(services: dict, host: Host, *, swarm: bool) -> dict:
    """Args:
        services: content of the role's ``meta/services.yml``.
        host: the host the role is deployed to.
        swarm: whether the deploy runs in swarm mode.

    Returns:
        The role variables of the document jail as that deploy resolves them,
        the answer of the stage's ``sysctl`` call included.
    """

    def lookup(name: str, *terms: str, **_kwargs: object) -> str:
        if name == "container":
            return "/config"
        if name == "config":
            _root, entity, key = terms[1].split(".")
            return services[entity][key]
        return ""

    known = {
        "application_id": VARS["application_id"],
        "lookup": lookup,
        "COLLABORA_CONTAINER": "collabora",
        "DOCKER_BIND_HOST": "127.0.0.1",
        "IS_SWARM_MODE": swarm,
        "COLLABORA_USERNS_RESTRICTIONS": VARS["COLLABORA_USERNS_RESTRICTIONS"],
        "collabora_userns": {"skipped": True},
    }
    if not swarm:
        asked = ast.literal_eval(rendered(SYSCTL, known))
        known["collabora_userns"] = {
            "stdout_lines": [
                f"{key} = {host.kernel[key]}" for key in asked if key in host.kernel
            ]
        }
    for name, source in VARS.items():
        if name.startswith("COLLABORA_SECCOMP_") or name == "COLLABORA_CHROOT_JAIL":
            known[name] = rendered(source, known)
    return known


def service(source: str, host: Host, *, swarm: bool) -> dict:
    """Args:
        source: compose template text.
        host: the host the role is deployed to.
        swarm: whether the deploy runs in swarm mode.

    Returns:
        The rendered ``collabora`` compose service.
    """
    text = rendered(source, role_variables(SERVICES, host, swarm=swarm))
    return load_yaml_str(text)["services"]["collabora"]


def held(service: dict) -> set[str]:
    """Args:
        service: the rendered service.

    Returns:
        The capabilities Docker leaves the container, without ``CAP_``.
    """
    dropped = set(service.get("cap_drop", []))
    kept = set() if "ALL" in dropped else DOCKER_CAPABILITIES - dropped
    return kept | set(service.get("cap_add", []))


def options(service: dict, *, swarm: bool) -> list[str]:
    """Args:
        service: the rendered service.
        swarm: whether ``docker stack deploy`` starts it.

    Returns:
        The ``security_opt`` entries in force: ``docker stack deploy`` drops them.
    """
    return [] if swarm else service.get("security_opt", [])


def helper_jail(capabilities: set[str], in_force: list[str], *, mounts: bool) -> str:
    """Args:
        capabilities: the capabilities the container holds, without ``CAP_``.
        in_force: the ``security_opt`` entries in force.
        mounts: whether AppArmor lets the container mount.

    Returns:
        The jail coolwsd builds without a mount namespace.
    """
    if NO_NEW_PRIVILEGES in in_force or not capabilities >= HELPER:
        return "Landlock"
    if mounts and "SYS_ADMIN" in capabilities:
        return "chroot"
    return "chroot, files copied"


def jail(source: str, host: Host, *, swarm: bool) -> str:
    """Args:
        source: compose template text.
        host: the host the role is deployed to.
        swarm: whether the deploy runs in swarm mode.

    Returns:
        The first jail in coolwsd's order the rendered container can build, in
        the words of the README; ``none`` where coolwsd enters the mount
        namespace and then cannot ``chroot`` into it.
    """
    collabora = service(source, host, swarm=swarm)
    in_force = options(collabora, swarm=swarm)
    capabilities = held(collabora)
    known = role_variables(SERVICES, host, swarm=swarm)
    profile = f"seccomp={rendered(DOWNLOAD['dest'], known)}" in in_force
    mounts = not host.apparmor or "apparmor=unconfined" in in_force
    if host.grants_userns and mounts and (profile or "SYS_ADMIN" in capabilities):
        chroots = profile or "SYS_CHROOT" in capabilities
        return "mount namespace" if chroots else "none"
    return helper_jail(capabilities, in_force, mounts=mounts)


def planted(old: str, new: str) -> str:
    if COMPOSE.count(old) != 1:
        raise AssertionError(f"the plant {old!r} does not occur exactly once")
    return COMPOSE.replace(old, new)


class TestDocumentJail(unittest.TestCase):
    def test_each_host_gets_the_jail_the_readme_names(self) -> None:
        for host, compose, swarm in (
            (PLAIN, "mount namespace", "mount namespace"),
            (APPARMOR, "mount namespace", "chroot, files copied"),
            (UBUNTU, "chroot", "chroot, files copied"),
            (NO_CLONE, "chroot", "chroot, files copied"),
            (NO_USERNS, "chroot", "chroot"),
        ):
            with self.subTest(host=host):
                self.assertEqual(jail(COMPOSE, host, swarm=False), compose)
                self.assertEqual(jail(COMPOSE, host, swarm=True), swarm)

    def test_compose_holds_no_right_where_the_kernel_grants_the_namespace(self) -> None:
        for host in (PLAIN, APPARMOR):
            with self.subTest(host=host):
                collabora = service(COMPOSE, host, swarm=False)
                self.assertEqual(held(collabora), set())
                self.assertIn(NO_NEW_PRIVILEGES, options(collabora, swarm=False))

    def test_no_capability_is_spare(self) -> None:
        without = {
            "SYS_ADMIN": (
                (PLAIN, True, "chroot, files copied"),
                (UBUNTU, False, "chroot, files copied"),
            ),
            "SYS_CHROOT": ((PLAIN, True, "none"), (UBUNTU, False, "Landlock")),
            "CHOWN": ((APPARMOR, True, "Landlock"), (UBUNTU, False, "Landlock")),
            "FOWNER": ((APPARMOR, True, "Landlock"), (UBUNTU, False, "Landlock")),
        }
        for host, swarm in ((PLAIN, True), (UBUNTU, False)):
            self.assertEqual(held(service(COMPOSE, host, swarm=swarm)), set(without))
        for capability, cases in without.items():
            less = planted(f"      - {capability}\n", "")
            for host, swarm, fallback in cases:
                with self.subTest(capability=capability, host=host, swarm=swarm):
                    self.assertEqual(jail(less, host, swarm=swarm), fallback)

    def test_the_download_is_the_profile_of_the_pinned_image(self) -> None:
        for version, tag in (
            ("26.04.6.2.1", "cp-26.04.6-2"),
            ("27.10.12.3.14", "cp-27.10.12-3"),
        ):
            with self.subTest(version=version):
                services = copy.deepcopy(SERVICES)
                services["collabora"]["version"] = version
                known = role_variables(services, PLAIN, swarm=False)
                self.assertIn(f"/{tag}/", rendered(DOWNLOAD["url"], known))

    def test_a_moved_pin_is_downloaded_again_and_checked(self) -> None:
        pinned = role_variables(SERVICES, PLAIN, swarm=False)
        for key, value in (("version", "26.04.6.3.1"), ("seccomp_sha256", "f" * 64)):
            with self.subTest(key=key):
                services = copy.deepcopy(SERVICES)
                services["collabora"][key] = value
                moved = role_variables(services, PLAIN, swarm=False)
                self.assertNotEqual(
                    rendered(DOWNLOAD["dest"], pinned),
                    rendered(DOWNLOAD["dest"], moved),
                )
                self.assertEqual(
                    rendered(DOWNLOAD["checksum"], moved),
                    f"sha256:{services['collabora']['seccomp_sha256']}",
                )

    def test_the_stage_runs_only_where_the_profile_is_in_force(self) -> None:
        for swarm in (False, True):
            with self.subTest(swarm=swarm):
                runs = rendered(
                    f"{{{{ {STAGE['when']} }}}}", {"IS_COMPOSE_MODE": not swarm}
                )
                in_force = options(service(COMPOSE, PLAIN, swarm=swarm), swarm=swarm)
                self.assertEqual(runs, str(bool(in_force)))

    def test_negative_control_a_missing_security_option_is_caught(self) -> None:
        for option in (
            '"seccomp={{ COLLABORA_SECCOMP_PROFILE }}"',
            "apparmor=unconfined",
        ):
            with self.subTest(option=option):
                source = planted(f"      - {option}\n", "")
                self.assertEqual(jail(source, APPARMOR, swarm=False), "Landlock")

    def test_negative_control_an_undropped_capability_is_caught(self) -> None:
        undropped = planted("    cap_drop:\n      - ALL\n", "")
        self.assertEqual(
            held(service(undropped, PLAIN, swarm=False)), DOCKER_CAPABILITIES
        )


if __name__ == "__main__":
    unittest.main()
