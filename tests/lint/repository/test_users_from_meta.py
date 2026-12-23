from __future__ import annotations

import re
import shlex
import unittest
from pathlib import Path
from typing import TYPE_CHECKING, Any

from utils.annotations.suppress import is_suppressed_at, is_suppressed_for_key
from utils.cache.files import iter_project_files, read_text
from utils.cache.yaml import load_yaml_any, load_yaml_str
from utils.roles.mapping import (
    ROLE_FILE_META_SERVICES,
    ROLE_FILE_META_USERS,
    ROLE_FILE_META_VOLUMES,
)

from . import PROJECT_ROOT

if TYPE_CHECKING:
    from collections.abc import Iterator

_RULE = "users-from-meta"
_KEY_RULE = "users-key-role-prefix"
_ALWAYS_ALLOWED = frozenset({"root", "0"})
_NOT_YET_MIGRATED = frozenset(
    {
        "svc-db-openldap",
        "web-app-confluence",
        "web-app-flowise",
        "web-app-friendica",
        "web-app-hugo",
        "web-app-jenkins",
        "web-app-jira",
        "web-app-shopware",
        "web-app-yourls",
    }
)
_SEPARATORS = frozenset({"&&", "||", ";", "|", "&", "(", ")"})
_IDENTITY_FLAGS = {
    "useradd": frozenset({"-u", "--uid", "-g", "--gid", "-G", "--groups"}),
    "usermod": frozenset({"-u", "--uid", "-g", "--gid", "-G", "--groups"}),
    "groupadd": frozenset({"-g", "--gid"}),
    "groupmod": frozenset({"-g", "--gid", "-n", "--new-name"}),
    "adduser": frozenset({"-u", "--uid", "--gid", "-G", "--ingroup"}),
    "addgroup": frozenset({"-g", "--gid"}),
}
_VALUE_FLAGS = {
    "useradd": frozenset(
        {"-d", "--home-dir", "-s", "--shell", "-c", "--comment", "-k", "--skel"}
        | {"-K", "--key", "-e", "--expiredate", "-f", "--inactive", "-p"}
        | {"--password", "-b", "--base-dir", "-R", "--root", "-Z"}
    ),
    "usermod": frozenset(
        {"-d", "--home", "-s", "--shell", "-c", "--comment", "-l", "--login"}
        | {"-e", "--expiredate", "-f", "--inactive", "-p", "--password"}
        | {"-R", "--root", "-Z"}
    ),
    "groupadd": frozenset({"-K", "--key", "-p", "--password", "-R", "--root"}),
    "groupmod": frozenset({"-p", "--password", "-R", "--root"}),
    "adduser": frozenset(
        {"-g", "--gecos", "--comment", "-h", "--home", "-s", "--shell", "-k"}
        | {"--conf", "--firstuid", "--lastuid", "--firstgid", "--lastgid"}
    ),
    "addgroup": frozenset({"--conf", "--firstgid", "--lastgid"}),
}
_OWNER_COMMANDS = frozenset({"chown", "chgrp"})
_SWITCH_COMMANDS = frozenset({"gosu", "su-exec"})
_ENGINES = frozenset({"container", "docker", "podman", "nerdctl"})
_ENGINE_SUBCOMMANDS = frozenset({"exec", "run"})
_ENGINE_USER_FLAGS = frozenset({"-u", "--user"})
_ENGINE_VALUE_FLAGS = frozenset(
    {"-e", "--env", "--env-file", "-w", "--workdir", "--network", "-v"}
    | {"--volume", "--name", "--entrypoint", "--mount", "-p", "--publish"}
    | {"--platform", "--pull", "-l", "--label", "--tmpfs", "--cpus", "-m"}
    | {"--memory", "--add-host", "--dns", "-h", "--hostname", "--cap-add"}
    | {"--cap-drop", "--security-opt", "--device", "--gpus", "--detach-keys"}
)
_SU_VALUE_FLAGS = frozenset(
    {"-c", "--command", "-s", "--shell", "-g", "--group", "-G", "--supp-group"}
)
_SUDO_USER_FLAGS = frozenset({"-u", "--user", "-g", "--group"})
_SUDO_VALUE_FLAGS = frozenset({"-C", "-D", "-h", "-p", "-r", "-t", "-U", "-T"})
_COMMAND_PREFIXES = frozenset(
    {"exec", "-exec", "-execdir", "env", "nohup", "xargs", "then", "do"}
    | {"else", "if", "!", "time", "command", "-"}
)
_COMPOSE_USER = re.compile(r"^\s*user:\s*(?P<value>\S.*?)\s*$")
_TASK_OWNER = re.compile(r"^\s*(?:-\s+)?(?P<key>owner|group):\s*(?P<value>\S.*?)\s*$")
_USER_VARIABLE = re.compile(
    r"^(?P<key>[A-Z0-9_]*(?:USER|UID|GID|OWNER|USER_ID|GROUP_ID|RUN_AS))"
    r":\s*(?P<value>\S.*?)\s*$"
)
_BOOLEANS = frozenset({"true", "false", "yes", "no"})
_YAML_NAME = re.compile(r"^\s*(?:-\s+)?name:")
_DOCKER_CHOWN = re.compile(r"--chown=(?P<value>\S+)")
_SHELL_SUFFIXES = (".sh", ".sh.j2", ".bash", ".bash.j2")
_YAML_SUFFIXES = (".yml", ".yaml")
_VARIABLE_DIRS = frozenset({"vars", "defaults"})
_TASK_DIRS = frozenset({"tasks", "handlers"})


def _relative(path: str) -> str:
    return Path(path).relative_to(PROJECT_ROOT).as_posix()


def _is_literal(value: str) -> bool:
    """
    Args:
        value: one user, group or id value.

    Returns:
        Whether the value is written out rather than expanded.
    """
    text = value.strip().strip("'\"")
    if not text or text in _ALWAYS_ALLOWED:
        return False
    return "$" not in text and "{{" not in text and "{%" not in text


def _literal_parts(spec: str) -> list[str]:
    """
    Args:
        spec: a ``chown``/``USER``/``user:`` value, ``owner[:group]``.

    Returns:
        The written-out parts of the spec.
    """
    return [part for part in spec.strip().strip("'\"").split(":") if _is_literal(part)]


def _logical_lines(lines: list[str]) -> Iterator[tuple[int, str]]:
    """
    Args:
        lines: the file's physical lines.

    Returns:
        ``(first_line_number, text)`` per logical line, continuations joined.
    """
    start, buffer = 0, []
    for number, line in enumerate(lines, start=1):
        if not buffer:
            start = number
        if buffer and line.lstrip().startswith("#"):
            continue
        stripped = line.rstrip()
        if stripped.endswith("\\"):
            buffer.append(stripped[:-1])
            continue
        buffer.append(line)
        yield start, " ".join(buffer)
        buffer = []
    if buffer:
        yield start, " ".join(buffer)


def _segments(command: str, *, quoted: bool = True) -> list[list[str]]:
    """
    Args:
        command: one logical shell line, or one YAML line carrying a command.
        quoted: split with shell quoting; off for YAML, whose quotes wrap the
            whole scalar instead of single words.

    Returns:
        The tokens of each simple command in the line.
    """
    tokens: list[str] = []
    if quoted:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        try:
            tokens = list(lexer)
        except ValueError:
            quoted = False
    if not quoted:
        tokens = [word.strip("'\",;") or word for word in command.split()]
    segments: list[list[str]] = [[]]
    for token in tokens:
        if token in _SEPARATORS:
            segments.append([])
        else:
            segments[-1].append(token)
    return [segment for segment in segments if segment]


def _is_command_at(tokens: list[str], index: int) -> bool:
    if index == 0:
        return True
    previous = tokens[index - 1]
    return previous in _COMMAND_PREFIXES or previous.endswith(":")


def _command_literals(tokens: list[str]) -> list[str]:
    """
    Args:
        tokens: one simple command, already split.

    Returns:
        The written-out users, groups and ids it names.
    """
    for index, token in enumerate(tokens):
        if not _is_command_at(tokens, index):
            continue
        name = token.rsplit("/", 1)[-1]
        rest = tokens[index + 1 :]
        if name in _OWNER_COMMANDS:
            return _owner_literals(rest)
        if name in _IDENTITY_FLAGS:
            return _identity_literals(name, rest)
        if name in _SWITCH_COMMANDS:
            return _switch_literals(rest, frozenset(), frozenset())
        if name == "su":
            return _switch_literals(rest, frozenset(), _SU_VALUE_FLAGS)
        if name == "sudo":
            return _switch_literals(
                rest, _SUDO_USER_FLAGS, _SUDO_VALUE_FLAGS, positional=False
            )
        if name in _ENGINES:
            return _engine_literals(rest)
    return []


def _switch_literals(
    arguments: list[str],
    user_flags: frozenset[str],
    value_flags: frozenset[str],
    *,
    positional: bool = True,
) -> list[str]:
    """
    Args:
        arguments: the tokens after ``gosu``/``su-exec``/``su``/``sudo``.
        user_flags: options whose value names a user or group.
        value_flags: options whose value is anything else.
        positional: whether the first positional argument names the user.

    Returns:
        The written-out users and groups, then those of the command run as them.
    """
    found: list[str] = []
    expects: str | None = None
    for index, argument in enumerate(arguments):
        if expects is not None:
            if expects == "identity":
                found.extend(_literal_parts(argument))
            expects = None
            continue
        flag, _, inline = argument.partition("=")
        if flag in user_flags:
            if inline:
                found.extend(_literal_parts(inline))
            else:
                expects = "identity"
        elif flag in value_flags:
            expects = None if inline else "value"
        elif argument == "-" or argument.startswith("-"):
            continue
        else:
            if positional:
                found.extend(_literal_parts(argument))
                return found + _command_literals(arguments[index + 1 :])
            return found + _command_literals(arguments[index:])
    return found


def _engine_literals(arguments: list[str]) -> list[str]:
    """
    Args:
        arguments: the tokens after ``container``/``docker``/``podman``.

    Returns:
        The written-out users of an ``exec``/``run`` ``--user`` option.
    """
    positions = [i for i, a in enumerate(arguments[:3]) if a in _ENGINE_SUBCOMMANDS]
    if not positions:
        return []
    found: list[str] = []
    expects: str | None = None
    for argument in arguments[positions[0] + 1 :]:
        if expects is not None:
            if expects == "identity":
                found.extend(_literal_parts(argument))
            expects = None
            continue
        flag, _, inline = argument.partition("=")
        if flag in _ENGINE_USER_FLAGS:
            if inline:
                found.extend(_literal_parts(inline))
            else:
                expects = "identity"
        elif flag in _ENGINE_VALUE_FLAGS:
            expects = None if inline else "value"
        elif not argument.startswith("-"):
            break
    return found


def _owner_literals(arguments: list[str]) -> list[str]:
    for argument in arguments:
        if argument.startswith("--reference"):
            return []
        if not argument.startswith("-"):
            return _literal_parts(argument)
    return []


def _identity_literals(command: str, arguments: list[str]) -> list[str]:
    found: list[str] = []
    expects: str | None = None
    for argument in arguments:
        if expects is not None:
            if expects == "identity":
                found.extend(v for v in argument.split(",") if _is_literal(v))
            expects = None
            continue
        flag, _, inline = argument.partition("=")
        if re.fullmatch(r"-[A-Za-z]{2,}", flag):
            flag = f"-{flag[-1]}"
        if flag in _IDENTITY_FLAGS[command]:
            if inline:
                found.extend(v for v in inline.split(",") if _is_literal(v))
            else:
                expects = "identity"
        elif flag in _VALUE_FLAGS[command]:
            expects = None if inline else "value"
        elif not argument.startswith("-") and _is_literal(argument):
            found.append(argument)
    return found


def _command_findings(lines: list[str], *, quoted: bool) -> Iterator[tuple[int, str]]:
    for number, text in _logical_lines(lines):
        if text.lstrip().startswith("#"):
            continue
        if not quoted and _YAML_NAME.match(text):
            continue
        command = text if quoted else text.split(" #", 1)[0]
        for segment in _segments(command, quoted=quoted):
            for literal in _command_literals(segment):
                yield number, literal


def _shell_findings(lines: list[str]) -> Iterator[tuple[int, str]]:
    return _command_findings(lines, quoted=True)


def _yaml_command_findings(lines: list[str]) -> Iterator[tuple[int, str]]:
    return _command_findings(lines, quoted=False)


def _variable_findings(lines: list[str]) -> Iterator[tuple[int, str]]:
    for number, line in enumerate(lines, start=1):
        match = _USER_VARIABLE.match(line.split(" #", 1)[0])
        if match and match.group("value").strip("'\"").lower() not in _BOOLEANS:
            for literal in _literal_parts(match.group("value")):
                yield number, literal


def _dockerfile_findings(lines: list[str]) -> Iterator[tuple[int, str]]:
    for number, text in _logical_lines(lines):
        instruction, _, body = text.strip().partition(" ")
        keyword = instruction.upper()
        if keyword == "USER":
            for literal in _literal_parts(body):
                yield number, literal
        elif keyword in ("COPY", "ADD"):
            for match in _DOCKER_CHOWN.finditer(body):
                for literal in _literal_parts(match.group("value")):
                    yield number, literal
        elif keyword == "RUN":
            for segment in _segments(body):
                for literal in _command_literals(segment):
                    yield number, literal


def _regex_findings(
    lines: list[str], pattern: re.Pattern[str]
) -> Iterator[tuple[int, str]]:
    for number, line in enumerate(lines, start=1):
        match = pattern.match(line.split(" #", 1)[0])
        if match:
            for literal in _literal_parts(match.group("value")):
                yield number, literal


def _compose_findings(lines: list[str]) -> Iterator[tuple[int, str]]:
    return _regex_findings(lines, _COMPOSE_USER)


def _task_findings(lines: list[str]) -> Iterator[tuple[int, str]]:
    return _regex_findings(lines, _TASK_OWNER)


def _uid_keys(node: Any, *, literal_only: bool, path: str = "") -> Iterator[str]:
    """
    Args:
        node: a parsed YAML document or part of it.
        literal_only: report only ``uid``/``gid`` keys with a written-out value.
        path: dotted path of ``node`` inside the document.

    Returns:
        The dotted path of every reported ``uid``/``gid`` key.
    """
    if isinstance(node, dict):
        for key, value in node.items():
            child = f"{path}.{key}" if path else str(key)
            if key in ("uid", "gid") and (not literal_only or _is_literal(str(value))):
                yield child
            yield from _uid_keys(value, literal_only=literal_only, path=child)
    elif isinstance(node, list):
        for index, value in enumerate(node):
            yield from _uid_keys(
                value, literal_only=literal_only, path=f"{path}[{index}]"
            )


def _role_part(path: str) -> list[str] | None:
    parts = _relative(path).split("/")
    return parts if len(parts) > 2 and parts[0] == "roles" else None


def collect_findings(skipped: frozenset[str]) -> list[str]:
    """
    Args:
        skipped: role names whose files are not scanned.

    Returns:
        One ``path:line: value`` entry per written-out user or id.
    """
    findings: list[str] = []
    for path in iter_project_files(exclude_tests=True):
        parts = _role_part(path)
        if parts is None or parts[1] in skipped:
            continue
        name = parts[-1]
        scanners = []
        if name == "Dockerfile" or name.startswith("Dockerfile."):
            scanners.append(_dockerfile_findings)
        if name.endswith(_SHELL_SUFFIXES):
            scanners.append(_shell_findings)
        if parts[2] == "templates" and (
            name.startswith("compose") or name == "services.yml.j2"
        ):
            scanners.append(_compose_findings)
        if parts[2] in _TASK_DIRS and name.endswith(_YAML_SUFFIXES):
            scanners.extend((_task_findings, _yaml_command_findings))
        if parts[2] in _VARIABLE_DIRS and name.endswith(_YAML_SUFFIXES):
            scanners.extend((_variable_findings, _yaml_command_findings))
        role_file = "/".join(parts[2:])
        if role_file in (ROLE_FILE_META_SERVICES, ROLE_FILE_META_VOLUMES):
            document = load_yaml_any(path, default_if_missing={})
            literal_only = role_file == ROLE_FILE_META_VOLUMES
            findings.extend(
                f"{_relative(path)}: key {key}"
                for key in _uid_keys(document, literal_only=literal_only)
            )
        if not scanners:
            continue
        lines = read_text(path).splitlines()
        for scanner in scanners:
            findings.extend(
                f"{_relative(path)}:{number}: {literal}"
                for number, literal in scanner(lines)
                if not is_suppressed_at(lines, number, _RULE)
            )
    return sorted(set(findings))


def role_prefixed_keys(role: str, text: str) -> list[str]:
    """
    Args:
        role: name of the role directory that owns the users file.
        text: the content of the role's ``meta/users.yml``.

    Returns:
        Every user key that is the role name or starts with ``<role>-`` and
        carries no ``users-key-role-prefix`` marker.
    """
    document = load_yaml_str(text) or {}
    lines = text.splitlines()
    return [
        str(key)
        for key in document
        if (str(key) == role or str(key).startswith(f"{role}-"))
        and not is_suppressed_for_key(lines, str(key), _KEY_RULE)
    ]


def collect_key_findings() -> list[str]:
    """
    Returns:
        One ``path: key`` entry per role-prefixed user key in the repository.
    """
    findings: list[str] = []
    for path in iter_project_files():
        parts = _role_part(path)
        if parts is None or "/".join(parts[2:]) != ROLE_FILE_META_USERS:
            continue
        findings.extend(
            f"{_relative(path)}: {key}"
            for key in role_prefixed_keys(parts[1], read_text(path))
        )
    return sorted(findings)


class TestUsersFromMeta(unittest.TestCase):
    def test_roles_exist(self) -> None:
        self.assertTrue(
            (PROJECT_ROOT / "roles").is_dir(),
            "no roles directory; the scan would pass vacuously",
        )

    def test_every_not_yet_migrated_role_still_writes_out_a_user(self) -> None:
        findings = collect_findings(frozenset())
        migrated = sorted(
            role
            for role in _NOT_YET_MIGRATED
            if not any(f.startswith(f"roles/{role}/") for f in findings)
        )
        self.assertEqual(
            migrated, [], "these roles are migrated; drop them from _NOT_YET_MIGRATED"
        )

    def test_no_written_out_user_or_uid(self) -> None:
        findings = collect_findings(_NOT_YET_MIGRATED)
        self.assertFalse(
            findings,
            f"{len(findings)} written-out user(s) or id(s). Declare the user in "
            "the role's meta/users.yml (scope: container for an image user), "
            "read it through lookup('users', '<key>') and pass it on as a build "
            "argument, environment variable or task value:\n\n"
            + "\n".join(f"  {finding}" for finding in findings),
        )

    def test_no_user_key_starts_with_its_role(self) -> None:
        findings = collect_key_findings()
        self.assertFalse(
            findings,
            f"{len(findings)} user key(s) start with their role id. Key a user "
            "by its general name: a container user by its username, shared by "
            "every role whose image ships the same username, uid and gid:\n\n"
            + "\n".join(f"  {finding}" for finding in findings),
        )


if __name__ == "__main__":
    unittest.main()
