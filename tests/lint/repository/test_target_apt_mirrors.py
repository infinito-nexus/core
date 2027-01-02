import unittest

from utils import PROJECT_ROOT
from utils.cache.files import read_text

from . import dockerfile_instructions, shell_commands

DOCKERFILE = "compose/target/Dockerfile"
CONTEXT_NAME = "install"
MIRROR_SCRIPTS = ("apt-mirrors.sh", "dnf-mirrors.sh")
MIRROR_ARGS = (
    "INFINITO_APT_UBUNTU_MIRRORS",
    "INFINITO_APT_UBUNTU_PORTS_MIRRORS",
    "INFINITO_DNF_FEDORA_MIRRORS",
)
INIT_SCRIPT = "target-init.sh"


def _first_run_of(commands, script):
    """Args:
        commands: the argv of every command the final stage's RUN executes.
        script: the basename of a script.

    Returns:
        The index of the first command that runs the script, or ``None``.
    """
    for index, argv in enumerate(commands):
        if argv[:1] == ["rm"]:
            continue
        if any(word.endswith("/" + script) for word in argv):
            return index
    return None


def _offences(text):
    """Args:
        text: the target's Dockerfile.

    Returns:
        Every way the final build stage misses the mirror setup.
    """
    instructions = dockerfile_instructions(text)
    starts = [i for i, (keyword, _) in enumerate(instructions) if keyword == "FROM"]
    stage = instructions[starts[-1] + 1 :] if starts else instructions
    offences = []
    declared = {
        arguments.split("=", 1)[0] for keyword, arguments in stage if keyword == "ARG"
    }
    offences.extend(f"ARG {name}" for name in MIRROR_ARGS if name not in declared)
    copied = [
        arguments
        for keyword, arguments in stage
        if keyword == "COPY" and arguments.startswith(f"--from={CONTEXT_NAME} ")
    ]
    offences.extend(
        f"COPY {script}"
        for script in MIRROR_SCRIPTS
        if not any(script in arguments.split() for arguments in copied)
    )
    commands = [
        argv
        for keyword, arguments in stage
        if keyword == "RUN"
        for argv in shell_commands(arguments)
    ]
    init = _first_run_of(commands, INIT_SCRIPT)
    for script in MIRROR_SCRIPTS:
        run = _first_run_of(commands, script)
        if run is None or init is None or run > init:
            offences.append(f"RUN {script} before {INIT_SCRIPT}")
    return offences


GOOD = (
    "ARG INFINITO_PARENT_IMAGE\n"
    "FROM ${INFINITO_PARENT_IMAGE}\n"
    "ARG INFINITO_APT_UBUNTU_MIRRORS\n"
    "ARG INFINITO_APT_UBUNTU_PORTS_MIRRORS\n"
    "ARG INFINITO_DNF_FEDORA_MIRRORS\n"
    "COPY --from=install apt-mirrors.sh dnf-mirrors.sh /tmp/m/\n"
    "COPY init.sh /tmp/target-init.sh\n"
    "RUN /bin/bash /tmp/m/apt-mirrors.sh && /bin/bash /tmp/m/dnf-mirrors.sh && \\\n"
    "  /bin/sh /tmp/target-init.sh && rm -rf /tmp/target-init.sh /tmp/m\n"
)


class TestTargetAptMirrors(unittest.TestCase):
    def test_target_dockerfile_runs_the_mirror_setup_first(self):  # nocheck: test.text-presence -- tokenizes the file into directives and commands; the rule taints tokenizer output  # fmt: skip
        self.assertEqual(_offences(read_text(str(PROJECT_ROOT / DOCKERFILE))), [])

    def test_positive_control_the_reference_dockerfile_passes(self):
        self.assertEqual(_offences(GOOD), [])

    def test_negative_control_a_missing_mirror_run_is_flagged(self):
        text = GOOD.replace("/bin/bash /tmp/m/apt-mirrors.sh && ", "")
        self.assertEqual(_offences(text), [f"RUN apt-mirrors.sh before {INIT_SCRIPT}"])

    def test_negative_control_a_mirror_run_after_init_is_flagged(self):
        text = GOOD.replace("RUN /bin/bash /tmp/m/apt-mirrors.sh && ", "RUN ").replace(
            "rm -rf /tmp/target-init.sh /tmp/m\n",
            "/bin/bash /tmp/m/apt-mirrors.sh && rm -rf /tmp/target-init.sh /tmp/m\n",
        )
        self.assertEqual(_offences(text), [f"RUN apt-mirrors.sh before {INIT_SCRIPT}"])

    def test_negative_control_an_arg_before_from_is_flagged(self):
        text = GOOD.replace("ARG INFINITO_APT_UBUNTU_MIRRORS\n", "").replace(
            "ARG INFINITO_PARENT_IMAGE\n",
            "ARG INFINITO_PARENT_IMAGE\nARG INFINITO_APT_UBUNTU_MIRRORS\n",
        )
        self.assertEqual(_offences(text), ["ARG INFINITO_APT_UBUNTU_MIRRORS"])

    def test_negative_control_a_missing_copy_is_flagged(self):
        text = GOOD.replace(" dnf-mirrors.sh /tmp/m/", " /tmp/m/")
        self.assertEqual(_offences(text), ["COPY dnf-mirrors.sh"])


if __name__ == "__main__":
    unittest.main()
