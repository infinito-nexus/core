from __future__ import annotations

import re
import unittest
from collections.abc import Mapping

from utils.annotations.suppress import is_suppressed_in_head
from utils.cache.files import PROJECT_ROOT, read_text
from utils.cache.yaml import load_yaml_any
from utils.roles.mapping import ROLE_FILE_META_MCP, ROLE_FILE_META_SERVICES

_RULE = "vhost-cross-cutting-include"

FLAVOUR_DIR = PROJECT_ROOT / "roles/sys-svc-proxy/templates/vhost"
EXTRA_SERVER_TEMPLATES = (
    PROJECT_ROOT / "roles/web-app-matrix/templates/synapse.conf.j2",
    PROJECT_ROOT / "roles/web-app-matrix/templates/flavor/ansible/synapse.conf.j2",
)
OVERRIDES = sorted((PROJECT_ROOT / "roles").glob("*/templates/proxy.conf.j2"))
SLOT_SCANNED = sorted([*OVERRIDES, *EXTRA_SERVER_TEMPLATES])
ACCESS_SLOT = "roles/sys-svc-proxy/templates/access/vhost.conf.j2"

_INCLUDE_RE = re.compile(r"""\{%-?\s*include\s+['"]([^'"]+)['"]""")

_LOCATION_SNIPPETS = "roles/sys-svc-proxy/templates/location/"


def flavour_includes() -> dict[str, set[str]]:
    """Return each shared flavour's include set, keyed by flavour name."""
    return {
        path.name: set(_INCLUDE_RE.findall(read_text(str(path))))
        for path in sorted(FLAVOUR_DIR.glob("*.conf.j2"))
    }


def carried_includes(content: str) -> set[str]:
    """Return the concerns an override carries, its own and a flavour's.

    An override that delegates to a shared flavour instead of replacing it
    carries everything that flavour includes. Reading its own text alone would
    report every concern the flavour holds as dropped, which is what the
    per-network dashboard and logout wrappers are.
    """
    present = set(_INCLUDE_RE.findall(content))
    flavours = flavour_includes()
    base = str(FLAVOUR_DIR.relative_to(PROJECT_ROOT))
    for include in tuple(present):
        if include.startswith(f"{base}/"):
            present |= flavours.get(include.rsplit("/", 1)[-1], set())
    return present


def required_includes() -> set[str]:
    """Return the includes every shared flavour carries.

    The intersection, not the union: a concern only one flavour needs is that
    flavour's business, while one both carry is what a vhost is expected to
    have regardless of shape. Location snippets are excluded because they are
    the part an override legitimately replaces.
    """
    sets = list(flavour_includes().values())
    if not sets:
        return set()
    common = set.intersection(*sets)
    return {inc for inc in common if not inc.startswith(_LOCATION_SNIPPETS)}


def role_of(path) -> str:
    """Return the role directory name of ``roles/<role>/templates/...``.

    Args:
        path: an absolute path under ``roles/``.
    """
    return path.relative_to(PROJECT_ROOT).parts[1]


def serves_mcp(role: str) -> bool:
    """Return whether a role declares an MCP endpoint path of its own.

    Args:
        role: the role directory name.
    """
    meta = PROJECT_ROOT / "roles" / role / ROLE_FILE_META_MCP
    if not meta.is_file():
        return False
    block = load_yaml_any(str(meta), default_if_missing={})
    if not isinstance(block, Mapping):
        return False
    return bool((block.get("endpoint") or {}).get("path"))


def scraped(role: str) -> bool:
    """Return whether the role's own vhost is expected to serve metrics.

    Args:
        role: the role directory name.
    """
    meta = PROJECT_ROOT / "roles" / role / ROLE_FILE_META_SERVICES
    if not meta.is_file():
        return False
    block = load_yaml_any(str(meta), default_if_missing={})
    if not isinstance(block, Mapping):
        return False
    prometheus = block.get("prometheus")
    if not isinstance(prometheus, Mapping):
        return False
    return (
        prometheus.get("enabled") is not False and prometheus.get("scrape") is not False
    )


def consumes_objstore(role: str) -> bool:
    """Return whether the role's own vhost has to route an object store.

    Args:
        role: the role directory name.
    """
    meta = PROJECT_ROOT / "roles" / role / ROLE_FILE_META_SERVICES
    if not meta.is_file():
        return False
    block = load_yaml_any(str(meta), default_if_missing={})
    if not isinstance(block, Mapping):
        return False
    for engine in ("seaweedfs", "minio"):
        entry = block.get(engine)
        if isinstance(entry, Mapping) and entry.get("enabled") is not False:
            return True
    return False


APPLIES = {
    "roles/sys-svc-proxy/templates/mcp/vhost.conf.j2": serves_mcp,
    "roles/web-app-prometheus/templates/nginx/locations.conf.j2": scraped,
    "roles/web-svc-seaweedfs/templates/nginx/locations.conf.j2": consumes_objstore,
}

SATISFIED_BY = {
    "roles/web-app-prometheus/templates/nginx/locations.conf.j2": {
        "roles/web-app-prometheus/templates/nginx/location.conf.j2",
    },
}


def missing_includes() -> list[str]:
    """Return one finding per override dropping a concern that applies to it.

    Applicability is decided per concern, not per override: a concern that
    renders nothing for this role is not demanded of it, and every other
    concern is. Gating the whole override on one concern's predicate is how
    web-app-peertube shipped a vhost that declared prometheus and served no
    metrics - the MCP skip hid the prometheus requirement along with it.

    A concern may also be met by a narrower include. The full prometheus
    partial ends in locations that proxy to the role's own backend, which a
    vhost-only role does not have; those roles carry the log_by_lua half alone
    and emit the same metric label.
    """
    findings = []
    for path in OVERRIDES:
        findings.extend(override_findings(path, read_text(str(path))))
    return findings


def override_findings(path, content: str) -> list[str]:
    """
    Args:
        path: the override's absolute path.
        content: the override's text.

    Returns:
        One finding per shared concern the override drops.
    """
    role = role_of(path)
    if is_suppressed_in_head(content.splitlines(), _RULE):
        return []
    present = carried_includes(content)
    findings = []
    for missing in sorted(required_includes() - present):
        if not APPLIES.get(missing, lambda _role: True)(role):
            continue
        if SATISFIED_BY.get(missing, set()) & present:
            continue
        rel = path.relative_to(PROJECT_ROOT)
        findings.append(f"{rel}: does not include {missing!r}")
    return findings


_SLOT_MARK = "\0access-slot\0"
_SLOT_INCLUDE_RE = re.compile(
    r"\{%[-+]?\s*include\s+['\"]" + re.escape(ACCESS_SLOT) + r"['\"]\s*[-+]?%\}"
)
_JINJA_RE = re.compile(r"\{%.*?%\}|\{\{.*?\}\}|\{#.*?#\}", re.DOTALL)
_OPEN_MARK = "\0open\0"
_CLOSE_MARK = "\0close\0"
_BRANCH_MARK_RE = re.compile("\0(?:open|close)\0")
_BRANCH_OPEN_RE = re.compile(
    r"\{%[-+]?\s*(?:(?:if|for|macro|call)\b.*?|set\s+\w+\s*(?:\|[^=%]*)?)[-+]?%\}",
    re.DOTALL,
)
_BRANCH_CLOSE_RE = re.compile(
    r"\{%[-+]?\s*(?:endif|endfor|endset|endmacro|endcall)\s*[-+]?%\}"
)
_SERVER_RE = re.compile(r"(?m)^\s*server\s*\{")
_COMMENT_RE = re.compile(r"(?m)(?:^|(?<=\s))(?:#|--)[^\n]*")
_STRING_RE = re.compile(r"\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'")


def scrubbed(content: str) -> str:
    """
    Args:
        content: the template text.

    Returns:
        The template with the slot marked and Jinja, comments and string
        literals dropped; a Jinja branch inside a dropped comment or string
        keeps its mark, a slot there does not.
    """
    text = _SLOT_INCLUDE_RE.sub(_SLOT_MARK, content)
    text = _BRANCH_CLOSE_RE.sub(_CLOSE_MARK, _BRANCH_OPEN_RE.sub(_OPEN_MARK, text))
    text = _JINJA_RE.sub("", text)
    text = _COMMENT_RE.sub(lambda match: branch_marks(match.group()), text)
    return _STRING_RE.sub(lambda match: '""' + branch_marks(match.group()), text)


def branch_marks(text: str) -> str:
    """
    Args:
        text: the dropped text.

    Returns:
        The Jinja branch marks the dropped comment or string literal holds.
    """
    return "".join(_BRANCH_MARK_RE.findall(text))


def closing_brace(text: str, start: int) -> int | None:
    """
    Args:
        text: the scrubbed template.
        start: the index of an opening brace.

    Returns:
        The index of the brace closing the one at start, None when unbalanced.
    """
    depth = 0
    for index in range(start, len(text)):
        depth += {"{": 1, "}": -1}.get(text[index], 0)
        if depth == 0:
            return index
    return None


def server_blocks(content: str) -> list[str | None]:
    """
    Args:
        content: the template text.

    Returns:
        The body of every top-level ``server`` block the template writes
        itself; None for a block that never closes, or closes only after the
        next ``server`` opens.
    """
    text = scrubbed(content)
    starts = [match.end() - 1 for match in _SERVER_RE.finditer(text)]
    blocks: list[str | None] = []
    for position, start in enumerate(starts):
        end = closing_brace(text, start)
        limit = starts[position + 1] if position + 1 < len(starts) else len(text)
        blocks.append(
            text[start : end + 1] if end is not None and end < limit else None
        )
    return blocks


def slot_at_server_scope(block: str) -> bool:
    """
    Args:
        block: the scrubbed server block, braces included.

    Returns:
        Whether the block includes the slot unconditionally at server scope,
        outside every nested block and every Jinja branch opened within it.
    """
    depth, branches = 0, 0
    for index, char in enumerate(block):
        depth += {"{": 1, "}": -1}.get(char, 0)
        if block.startswith(_OPEN_MARK, index):
            branches += 1
        elif block.startswith(_CLOSE_MARK, index):
            branches = max(branches - 1, 0)
        elif depth == 1 and branches == 0 and block.startswith(_SLOT_MARK, index):
            return True
    return False


def servers_without_the_slot(path, content: str) -> list[str]:
    """
    Args:
        path: the override's absolute path.
        content: the override's text.

    Returns:
        One finding per own ``server`` block lacking the access slot at server
        scope, each block read on its own and no head ``nocheck`` lifting it.
    """
    rel = path.relative_to(PROJECT_ROOT)
    findings = []
    for index, block in enumerate(server_blocks(content), start=1):
        if block is None:
            findings.append(f"{rel}: server block {index} has unbalanced braces")
        elif not slot_at_server_scope(block):
            findings.append(
                f"{rel}: server block {index} does not include {ACCESS_SLOT!r} at server scope"
            )
    return findings


GATED_INCLUDES = (
    "roles/web-app-keycloak/templates/sso_proxy/endpoint.conf.j2",
    "roles/sys-svc-proxy/templates/headers/buffers.conf.j2",
)

ACL_INCLUDE = "roles/sys-svc-proxy/templates/location/sso_acl.conf.j2"


def sso_block(role: str) -> Mapping | None:
    """Return the role's ``sso`` service block from ``meta/services.yml``.

    Args:
        role: the role directory name.
    """
    meta = PROJECT_ROOT / "roles" / role / ROLE_FILE_META_SERVICES
    if not meta.is_file():
        return None
    block = load_yaml_any(str(meta), default_if_missing={})
    sso = block.get("sso") if isinstance(block, Mapping) else None
    return sso if isinstance(sso, Mapping) else None


def is_proxy_gated(role: str) -> bool:
    """Return whether oauth2-proxy fronts the role, per ``meta/services.yml``.

    Args:
        role: the role directory name.

    Mirrors ``utils.roles.applications.services.sso``: enabled and flavor
    ``oauth2``. An ``oidc`` role authenticates inside the application and its
    vhost carries no gate.
    """
    sso = sso_block(role)
    return (
        sso is not None and bool(sso.get("enabled")) and sso.get("flavor") == "oauth2"
    )


def declares_acl(role: str) -> bool:
    """Return whether the role declares ``services.sso.oauth2.acl``.

    Args:
        role: the role directory name.
    """
    sso = sso_block(role)
    oauth2 = sso.get("oauth2") if sso is not None else None
    return isinstance(oauth2, Mapping) and bool(oauth2.get("acl"))


def gated_without_the_gate() -> list[str]:
    """Return one finding per gated override missing a gate-only include.

    A gated vhost needs the oauth2-proxy endpoint to authenticate at all, and
    the raised header buffers because a Keycloak session cookie does not fit
    nginx's defaults. One that declares an ACL also needs the ACL locations,
    or the paths it opens stay behind the gate. None is in the shared
    flavours' intersection, so the rule above cannot ask for them; an override
    that flips to ``oauth2`` later would drop them without a word.
    """
    findings = []
    for path in OVERRIDES:
        role = role_of(path)
        if not is_proxy_gated(role):
            continue
        content = read_text(str(path))
        if is_suppressed_in_head(content.splitlines(), _RULE):
            continue
        required = GATED_INCLUDES + ((ACL_INCLUDE,) if declares_acl(role) else ())
        for missing in required:
            if missing not in content:
                rel = path.relative_to(PROJECT_ROOT)
                findings.append(f"{rel}: is proxy-gated but omits {missing!r}")
    return findings


class TestVhostCrossCuttingIncludes(unittest.TestCase):
    def test_no_override_drops_a_shared_concern(self) -> None:
        findings = missing_includes()
        self.assertEqual(
            [],
            findings,
            f"role vhost(s) dropping a cross-cutting include ({len(findings)}; "
            f"'# nocheck: {_RULE} <reason>' in the head of the override opts out):\n"
            + "\n".join(f"  - {f}" for f in findings),
        )

    def test_the_required_set_is_derived_and_not_empty(self) -> None:  # nocheck: test.text-presence -- vacuity guard on the derived include set  # fmt: skip
        """An empty set would pass every override without checking anything."""
        self.assertTrue(
            required_includes(),
            "no include is common to the shared flavours, so the rule is vacuous",
        )

    def test_the_mcp_policy_is_required(self) -> None:  # nocheck: test.text-presence -- reach guard of the derived include set  # fmt: skip
        """The concern this rule exists for must actually be in the set."""
        self.assertIn(
            "roles/sys-svc-proxy/templates/mcp/vhost.conf.j2", required_includes()
        )

    def test_the_lint_catches_an_override_without_the_access_slot(self) -> None:
        path = PROJECT_ROOT / "roles/web-app-openbao/templates/proxy.conf.j2"
        content = read_text(str(path))
        self.assertEqual(override_findings(path, content), [])
        stripped = re.sub(
            r"\{%-?\s*include\s+'" + re.escape(ACCESS_SLOT) + r"'\s*-?%\}", "", content
        )
        self.assertNotEqual(stripped, content)
        self.assertEqual(
            override_findings(path, stripped),
            [f"{path.relative_to(PROJECT_ROOT)}: does not include {ACCESS_SLOT!r}"],
        )

    def test_every_server_block_carries_the_access_slot(self) -> None:
        findings = [
            finding
            for path in SLOT_SCANNED
            for finding in servers_without_the_slot(path, read_text(str(path)))
        ]
        self.assertEqual([], findings, "\n".join(findings))

    def test_the_slot_check_catches_a_server_beside_a_flavour(self) -> None:
        path = PROJECT_ROOT / "roles/web-app-hermes/templates/proxy.conf.j2"
        content = read_text(str(path))
        stripped = _SLOT_INCLUDE_RE.sub("", content)
        self.assertNotEqual(stripped, content)
        self.assertEqual(servers_without_the_slot(path, content), [])
        self.assertEqual(override_findings(path, stripped), [])
        self.assertEqual(len(servers_without_the_slot(path, stripped)), 1)

    def test_a_brace_inside_a_literal_cannot_stretch_a_block(self) -> None:
        path = PROJECT_ROOT / "roles/web-app-example/templates/proxy.conf.j2"
        slot = "{% include '" + ACCESS_SLOT + "' %}"
        unguarded = (
            'server {\n  content_by_lua_block { ngx.say("{") -- }\n  }\n}\n'
            "server {\n  " + slot + "\n}\n"
        )
        findings = servers_without_the_slot(path, unguarded)
        self.assertEqual(len(findings), 1)
        self.assertIn("server block 1 ", findings[0])
        guarded = unguarded.replace(
            "server {\n  content", "server {\n  " + slot + "\n  content", 1
        )
        self.assertEqual(servers_without_the_slot(path, guarded), [])

    def test_an_unclosed_server_block_is_a_finding(self) -> None:
        path = PROJECT_ROOT / "roles/web-app-example/templates/proxy.conf.j2"
        slot = "{% include '" + ACCESS_SLOT + "' %}"
        self.assertIn(
            "unbalanced",
            servers_without_the_slot(
                path, "server {\n  " + slot + "\n  location / {\n}\n"
            )[0],
        )

    def test_a_slot_inside_a_location_does_not_guard_the_server(self) -> None:
        path = PROJECT_ROOT / "roles/web-app-example/templates/proxy.conf.j2"
        slot = "{% include '" + ACCESS_SLOT + "' %}"
        nested = "server {\n  location / {\n    " + slot + "\n  }\n}\n"
        at_scope = "server {\n  " + slot + "\n  location / {\n  }\n}\n"
        self.assertEqual(len(servers_without_the_slot(path, nested)), 1)
        self.assertEqual(servers_without_the_slot(path, at_scope), [])

    def test_a_slot_inside_a_jinja_branch_does_not_guard_the_server(self) -> None:
        path = PROJECT_ROOT / "roles/web-app-example/templates/proxy.conf.j2"
        slot = "{% include '" + ACCESS_SLOT + "' %}"
        branched = "server {\n  {% if false %}\n  " + slot + "\n  {% endif %}\n}\n"
        wrapped = "{% if true %}\nserver {\n  " + slot + "\n}\n{% endif %}\n"
        self.assertEqual(len(servers_without_the_slot(path, branched)), 1)
        self.assertEqual(servers_without_the_slot(path, wrapped), [])

    def test_a_slot_captured_by_set_macro_or_call_does_not_guard_the_server(
        self,
    ) -> None:
        path = PROJECT_ROOT / "roles/web-app-example/templates/proxy.conf.j2"
        slot = "{% include '" + ACCESS_SLOT + "' %}"
        for opener, closer in (
            ("{% set captured %}", "{% endset %}"),
            ("{% macro guard() %}", "{% endmacro %}"),
            ("{% call wrapper() %}", "{% endcall %}"),
        ):
            with self.subTest(opener=opener):
                captured = f"server {{\n  {opener}\n  {slot}\n  {closer}\n}}\n"
                self.assertEqual(len(servers_without_the_slot(path, captured)), 1)
        inline_set = "server {\n  {% set x = 1 %}\n  " + slot + "\n}\n"
        self.assertEqual(servers_without_the_slot(path, inline_set), [])

    def test_a_branch_in_a_comment_or_with_plus_control_still_counts(self) -> None:
        path = PROJECT_ROOT / "roles/web-app-example/templates/proxy.conf.j2"
        slot = "{% include '" + ACCESS_SLOT + "' %}"
        for opener, closer in (
            ("# {% if false %}", "# {% endif %}"),
            ("{%+ if false %}", "{%+ endif %}"),
            ("set $x '{% if false %}';", "set $y '{% endif %}';"),
        ):
            with self.subTest(opener=opener):
                hidden = f"server {{\n  {opener}\n  {slot}\n  {closer}\n}}\n"
                self.assertEqual(len(servers_without_the_slot(path, hidden)), 1)
        commented = "server {\n  # a plain comment\n  " + slot + "\n}\n"
        plus_slot = "server {\n  {%+ include '" + ACCESS_SLOT + "' +%}\n}\n"
        self.assertEqual(servers_without_the_slot(path, commented), [])
        self.assertEqual(servers_without_the_slot(path, plus_slot), [])

    def test_the_matrix_synapse_servers_are_scanned(self) -> None:
        self.assertLessEqual(set(EXTRA_SERVER_TEMPLATES), set(SLOT_SCANNED))
        self.assertTrue(all(path.is_file() for path in EXTRA_SERVER_TEMPLATES))

    def test_the_overrides_are_found(self) -> None:
        self.assertTrue(OVERRIDES, "no role-local proxy.conf.j2 was scanned")

    def test_a_gated_override_carries_its_gate(self) -> None:
        findings = gated_without_the_gate()
        self.assertEqual(
            [],
            findings,
            f"proxy-gated vhost(s) missing a gate include ({len(findings)}):\n"
            + "\n".join(f"  - {f}" for f in findings),
        )

    def test_a_gated_override_is_actually_reached(self) -> None:
        """Without one in the set the gate rule would pass over nothing."""
        self.assertTrue(
            [role_of(p) for p in OVERRIDES if is_proxy_gated(role_of(p))],
            "no role both overrides its vhost and is fronted by oauth2-proxy",
        )

    def test_an_acl_declaring_gated_override_is_actually_reached(self) -> None:
        """Without one the ACL requirement would pass over nothing."""
        self.assertTrue(
            [
                role_of(p)
                for p in OVERRIDES
                if is_proxy_gated(role_of(p)) and declares_acl(role_of(p))
            ],
            "no gated override declares services.sso.oauth2.acl",
        )

    def test_an_mcp_serving_override_is_actually_reached(self) -> None:
        """Most overrides serve no MCP, so the rule needs one that does."""
        reached = [role_of(p) for p in OVERRIDES if serves_mcp(role_of(p))]
        self.assertTrue(
            reached, "no role both overrides its vhost and declares an MCP endpoint"
        )

    def test_location_snippets_are_not_required(self) -> None:  # nocheck: test.text-presence -- asserts on the derived include set, not a file  # fmt: skip
        """Locations are what an override exists to replace."""
        self.assertFalse(
            [inc for inc in required_includes() if inc.startswith(_LOCATION_SNIPPETS)]
        )


if __name__ == "__main__":
    unittest.main()
