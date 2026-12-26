"""Answer the permission prompts of an unattended Claude Code cloud session.

Args:
    stdin: The hook input as JSON, with ``tool_name`` and ``tool_input``.

Returns:
    The decision as JSON on stdout.
"""

from __future__ import annotations

import json
import re
import sys

TOKEN = re.compile(
    r"""[ \t]*(?:(?P<pipe>\|)(?!\|)
    |(?P<quiet>2>&1|2>/dev/null)(?=[ \t|]|$)
    |(?P<word>(?:[\w@%+=:,./-]|'[^']*'|"[^"$`\\]*")+))""",
    re.VERBOSE | re.ASCII,
)
ENDPOINT = re.compile(
    r"(?:repos/(?:[\w.-]+|\{owner\})/(?:[\w.-]+|\{repo\})/[\w][^\s#%]*|search/\w+\?[^\s#]+)",
    re.ASCII,
)
CLOSED = re.compile(
    r"\.\.|/\.(?:/|$)|/(?:collaborators|hooks|keys|secret-scanning"
    r"|(?:organization-)?(?:secrets|variables))(?:/|$)",
    re.IGNORECASE,
)
FOREIGN = re.compile(
    r"git@|[^\s/]*@[^\s/]*:|(?!https://github\.com/).*://"
    r"|-[^-].|-t$|--(?:template|watch|web)(?:=|$)",
    re.DOTALL,
)
REPOSITORY = re.compile(r"[\w.-]+/[\w.-]+(?:,[\w.-]+/[\w.-]+)*", re.ASCII)
PROGRAM = re.compile(
    r"(?!.*\b(?:ENV|combinations|def|env|import|include|infinite|input_filename"
    r"|limit|range|recurse|repeat|until|while)\b).*",
    re.DOTALL,
)
ACCEPT = re.compile(r"Accept: ?[\w.+/-]+", re.ASCII)
GET = re.compile(r"GET")
DURATION = re.compile(r"\d+[smh]")
FILTERS = {
    "cat": (r"(?!)", r"(?!)", 0),
    "cut": (r"-s|-[bcdf].+", r"-[bcdf]", 0),
    "grep": (r"-[aEFchinoqvwx]+|-[ABCm]\d+", r"-[ABCm]", 1),
    "head": (r"-\d+|-[cn]\d+", r"-[cn]", 0),
    "jq": (r"-[cejrsS]+", r"(?!)", 1),
    "tail": (r"-\d+|-[cn]\d+", r"-[cn]", 0),
    "tr": (r"-[cdst]+", r"(?!)", 2),
    "wc": (r"-[clmw]+", r"(?!)", 0),
}
READS = {
    "issue": {"list", "status", "view"},
    "label": {"list"},
    "pr": {"checks", "diff", "list", "status", "view"},
    "release": {"list", "view"},
    "repo": {"list", "view"},
    "ruleset": {"check", "list", "view"},
    "run": {"list", "view"},
    "search": {"code", "commits", "issues", "prs", "repos"},
    "workflow": {"list", "view"},
}
VERB_VALUES = {
    "--jq": PROGRAM,
    "--repo": REPOSITORY,
    "-R": REPOSITORY,
    "-q": PROGRAM,
}
API_SWITCHES = {"--include", "--paginate", "--silent", "--slurp", "-i"}
API_VALUES = {
    "--cache": DURATION,
    "--header": ACCEPT,
    "--jq": PROGRAM,
    "--method": GET,
    "-H": ACCEPT,
    "-X": GET,
    "-q": PROGRAM,
}
INPUTS = {"command", "description", "timeout"}
REFUSED = (
    "Refused without asking: nobody answers prompts in this cloud session. "
    "Do not get this step done another way. Leave it out, note it under OPEN "
    "in your hand-over and go on. A local git commit is allowed as one single "
    "command. Reading GitHub is allowed as one single command: gh with one of "
    f"{', '.join(READS)} and a reading verb on github.com, or gh api below repos/OWNER/NAME/ "
    "or search/ without fields or template, short flags one by one, at most piped into "
    f"{', '.join(FILTERS)} that read no file. Every argument with special "
    "characters stands in single quotes."
)


def stages(command: str) -> list[list[str]] | None:
    """Split a command into the words of its pipeline.

    Args:
        command: The shell command.

    Returns:
        One word list per stage, or None when the command holds anything
        else than plain or quoted words, pipes and a silenced stderr.
    """
    found: list[list[str]] = [[]]
    position, text = 0, command.strip(" \t\n")
    while position < len(text):
        match = TOKEN.match(text, position)
        if not match:
            return None
        separated = text[position] in " \t|" or text[position - 1] == "|"
        if position and not separated:
            return None
        position = match.end()
        if match["pipe"]:
            found.append([])
        elif match["word"]:
            found[-1].append(re.sub(r"'([^']*)'|\"([^\"]*)\"", r"\1\2", match["word"]))
    return found


def filters(words: list[str]) -> bool:
    """Tell whether a stage only filters what it is piped.

    Args:
        words: The words of the stage, the program first.
    """
    if not words or words[0] not in FILTERS:
        return False
    switches, valued, most = FILTERS[words[0]]
    operands, rest = [], iter(words[1:])
    for word in rest:
        if re.fullmatch(valued, word):
            next(rest, None)
        elif not word.startswith("-"):
            operands.append(word)
        elif not re.fullmatch(switches, word):
            return False
    if words[0] == "jq" and not all(map(PROGRAM.fullmatch, operands)):
        return False
    return len(operands) <= most


def reads_api(arguments: list[str]) -> bool:
    """Tell whether the arguments of ``gh api`` describe one plain GET.

    Args:
        arguments: The words after ``gh api``.
    """
    endpoints, rest = [], iter(arguments)
    for word in rest:
        flag, joined, value = word.partition("=")
        if flag in API_VALUES:
            if not API_VALUES[flag].fullmatch(value if joined else next(rest, "")):
                return False
        elif word not in API_SWITCHES:
            endpoints.append(word)
    return (
        len(endpoints) == 1
        and bool(ENDPOINT.fullmatch(endpoints[0]))
        and not CLOSED.search(endpoints[0].partition("?")[0])
    )


def stays(word: str, after: str) -> bool:
    """Tell whether a word keeps a ``gh`` verb on github.com and without a program.

    Args:
        word: The word.
        after: The word behind it, which is its value when it is a flag.
    """
    flag, joined, value = word.partition("=")
    if FOREIGN.match(word):
        return False
    if flag not in VERB_VALUES:
        return True
    return bool(VERB_VALUES[flag].fullmatch(value if joined else after))


def reads_verb(area: str, verb: str, arguments: list[str]) -> bool:
    """Tell whether a ``gh`` verb reads from github.com and ends by itself.

    Args:
        area: The word after ``gh``.
        verb: The word after the area.
        arguments: The words after the verb.
    """
    if area not in READS or verb not in READS[area]:
        return False
    if "-w" in arguments and (area, verb) != ("run", "list"):
        return False
    if area == "repo" and any(word.count("/") > 1 for word in arguments):
        return False
    return all(map(stays, arguments, [*arguments[1:], ""]))


def reads_github(command: str) -> bool:
    """Tell whether a command only reads from GitHub.

    Args:
        command: The shell command.
    """
    found = stages(command)
    if not found or not all(map(filters, found[1:])):
        return False
    first = found[0]
    if len(first) < 3 or first[0] != "gh":
        return False
    if first[1] == "api":
        return reads_api(first[2:])
    return reads_verb(first[1], first[2], first[3:])


def commits(command: str) -> bool:
    """Tell whether a command is one single ``git commit``.

    Args:
        command: The shell command.
    """
    found = stages(command)
    return bool(found) and len(found) == 1 and found[0][:2] == ["git", "commit"]


def decide(request: dict) -> dict:
    """Decide on one permission prompt.

    Args:
        request: The hook input.
    """
    given = request["tool_input"]
    if request["tool_name"] == "Bash" and {"command"} <= given.keys() <= INPUTS:
        command = given["command"]
        if commits(command) or reads_github(command):
            return {"behavior": "allow"}
    return {"behavior": "deny", "message": REFUSED}


def main() -> int:
    output = {
        "hookEventName": "PermissionRequest",
        "decision": decide(json.load(sys.stdin)),
    }
    print(json.dumps({"hookSpecificOutput": output}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
