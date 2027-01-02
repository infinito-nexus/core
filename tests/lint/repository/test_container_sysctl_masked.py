"""Lint: every privileged systemd container of the DiD, swarm and infra stacks
masks systemd-sysctl.service.

A privileged container mounts /proc/sys read-write, so the systemd-sysctl it
boots applies the image's vendor sysctl.d files to the host kernel, among them
Debian's `kernel.core_pattern=core`. The infinito image masks the unit in the
root Dockerfile, the swarm node and the infra runner inherit it from that
image, and the target image masks it in its init script.

The target image lets one service make its SSH host keys, so its init script
masks the generators of the distributions too. One that runs beside that
service can leave a public key that does not belong to the private one, and
then a deploy fails only now and then."""

import unittest

from utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.cache.yaml import load_yaml_any

from . import dockerfile_commands, dockerfile_instructions, shell_commands

UNIT = "systemd-sysctl.service"
HOST_KEY_GENERATORS = (
    "sshd-keygen.service",
    "sshd-keygen.target",
    "sshdgenkeys.service",
)
MASKERS = {
    "Dockerfile": (dockerfile_commands, (UNIT,)),
    "compose/target/init.sh": (shell_commands, (UNIT, *HOST_KEY_GENERATORS)),
}
INHERITOR = "compose/swarm/Dockerfile"
INFINITO_IMAGE = "${INFINITO_IMAGE}"
COMPOSE_FILES = (
    "compose.yml",
    "compose/swarm/compose.yml",
    "compose/infra.yml",
)
MASKED_BUILD_CONTEXTS = {".", "compose/target"}


def _unmasked(commands, units):
    """Args:
        commands: the argv of every command an image build or init runs.
        units: the systemd units that must not start.

    Returns:
        The units no ``systemctl mask`` among the commands names.
    """
    masked = {
        unit
        for argv in commands
        if argv[:2] == ["systemctl", "mask"]
        for unit in argv[2:]
    }
    return [unit for unit in units if unit not in masked]


def _base_image(text):
    """Args:
        text: a Dockerfile.

    Returns:
        The image its final build stage starts from.
    """
    stages = [
        args for keyword, args in dockerfile_instructions(text) if keyword == "FROM"
    ]
    return stages[-1].split(maxsplit=1)[0] if stages else None


def _unmasked_privileged(services):
    offenders = []
    for name, service in (services or {}).items():
        if not isinstance(service, dict) or not service.get("privileged"):
            continue
        build = service.get("build")
        context = build.get("context") if isinstance(build, dict) else build
        image = str(service.get("image", ""))
        if context in MASKED_BUILD_CONTEXTS or image.startswith("${INFINITO_IMAGE"):
            continue
        offenders.append(name)
    return offenders


class TestContainerSysctlMasked(unittest.TestCase):
    def test_images_mask_their_units(self):  # nocheck: test.text-presence -- tokenizes the file into commands or directives; the rule taints tokenizer output  # fmt: skip
        for path, (commands, units) in MASKERS.items():
            with self.subTest(path=path):
                script = read_text(str(PROJECT_ROOT / path))
                self.assertEqual(_unmasked(commands(script), units), [])

    def test_derived_images_inherit_the_mask(self):
        self.assertEqual(
            _base_image(read_text(str(PROJECT_ROOT / INHERITOR))), INFINITO_IMAGE
        )

    def test_every_privileged_service_runs_a_masked_image(self):
        for path in COMPOSE_FILES:
            services = load_yaml_any(str(PROJECT_ROOT / path)).get("services", {})
            with self.subTest(path=path):
                self.assertTrue(any(s.get("privileged") for s in services.values()))
                self.assertEqual(_unmasked_privileged(services), [])

    def test_negative_control_a_dropped_mask_is_flagged(self):
        for script, missing in (
            ("RUN systemctl mask getty.target \\\n    tmp.mount\n", [UNIT]),
            ("RUN systemctl mask getty.target \\\n    systemd-sysctl.service\n", []),
            ("RUN systemctl unmask systemd-sysctl.service.d\n", [UNIT]),
        ):
            with self.subTest(script=script):
                self.assertEqual(
                    _unmasked(dockerfile_commands(script), (UNIT,)), missing
                )
        self.assertEqual(
            _unmasked(
                shell_commands("# systemctl mask systemd-sysctl.service\n"), (UNIT,)
            ),
            [UNIT],
        )

    def test_negative_control_an_unmasked_key_generator_is_named(self):
        script = (
            "systemctl mask sshd-keygen.service sshdgenkeys.service\n"
            "systemctl enable sshd-keygen.target\n"
        )
        self.assertEqual(
            _unmasked(shell_commands(script), HOST_KEY_GENERATORS),
            ["sshd-keygen.target"],
        )

    def test_negative_control_a_foreign_base_image_is_flagged(self):
        self.assertNotEqual(
            _base_image(f"FROM {INFINITO_IMAGE} AS build\nFROM debian:13\n"),
            INFINITO_IMAGE,
        )

    def test_negative_control_a_foreign_privileged_image_is_flagged(self):
        services = {"rogue": {"privileged": True, "image": "debian:13"}}
        self.assertEqual(_unmasked_privileged(services), ["rogue"])


if __name__ == "__main__":
    unittest.main()
