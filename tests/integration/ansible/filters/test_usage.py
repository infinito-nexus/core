import ast
import os
import re
import unittest
from pathlib import Path

from utils.cache.files import iter_project_files, read_text

SEARCH_EXTS = (".yml", ".yaml", ".j2", ".jinja2", ".tmpl", ".py")


def _iter_files(*, py_only: bool = False):
    exts = (".py",) if py_only else SEARCH_EXTS
    yield from iter_project_files(extensions=exts)


def _is_filter_plugins_dir(path: str) -> bool:
    parts = Path(path).parts
    return "filter_plugins" in parts or ("plugins" in parts and "filter" in parts)


def _read(path: str) -> str:
    try:
        return read_text(path)
    except Exception:
        return ""


# ---------------------------
# Filter definition extraction
# ---------------------------


class _FiltersCollector(ast.NodeVisitor):
    """
    Extract mappings returned by FilterModule.filters().
    Handles:
      return {'name': fn, "x": y}
      d = {'name': fn}; d.update({...}); return d
      return dict(name=fn, x=y)
    """

    def __init__(self):
        self.defs: list[tuple[str, str]] = []  # (filter_name, callable_name)

    def visit_Return(self, node: ast.Return):
        mapping = self._extract_mapping(node.value)
        for k, v in mapping:
            self.defs.append((k, v))

    def _extract_mapping(self, node) -> list[tuple[str, str]]:
        pairs: list[tuple[str, str]] = []

        if isinstance(node, ast.Dict):
            for k, v in zip(node.keys, node.values, strict=False):
                key = (
                    k.value
                    if isinstance(k, ast.Constant) and isinstance(k.value, str)
                    else None
                )
                val = self._name_of(v)
                if key:
                    pairs.append((key, val))
            return pairs

        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "dict"
        ):
            pairs.extend(
                (kw.arg, self._name_of(kw.value))
                for kw in node.keywords or []
                if kw.arg
            )
            return pairs

        if isinstance(node, ast.Name):
            return []

        return []

    @staticmethod
    def _name_of(v) -> str:
        if isinstance(v, ast.Name):
            return v.id
        if isinstance(v, ast.Attribute):
            return v.attr
        return ""


def _collect_filters_from_filters_method(
    func: ast.FunctionDef,
) -> list[tuple[str, str]]:
    """
    Walks the function to assemble any mapping that flows into the return.
    We capture direct return dicts and also a common pattern:
        d = {...}
        d.update({...})
        return d
    """
    collector = _FiltersCollector()
    collector.visit(func)

    name_dicts: dict[str, list[tuple[str, str]]] = {}
    returns: list[str] = []

    for n in ast.walk(func):
        if isinstance(n, ast.Assign):
            if len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
                tgt = n.targets[0].id
                pairs = _FiltersCollector()._extract_mapping(n.value)
                if pairs:
                    name_dicts.setdefault(tgt, []).extend(pairs)
        elif isinstance(n, ast.Call):
            if isinstance(n.func, ast.Attribute) and n.func.attr == "update":
                obj = n.func.value
                if isinstance(obj, ast.Name):
                    add_pairs = _FiltersCollector()._extract_mapping(
                        n.args[0] if n.args else None
                    )
                    if add_pairs:
                        name_dicts.setdefault(obj.id, []).extend(add_pairs)
        elif isinstance(n, ast.Return) and isinstance(n.value, ast.Name):
            returns.append(n.value.id)

    for rname in returns:
        for p in name_dicts.get(rname, []):
            collector.defs.append(p)

    seen = set()
    out: list[tuple[str, str]] = []
    for k, v in collector.defs:
        if (k, v) not in seen:
            seen.add((k, v))
            out.append((k, v))
    return out


def _ast_collect_filters_from_file(path: str) -> list[tuple[str, str, str]]:
    code = _read(path)
    if not code:
        return []
    try:
        tree = ast.parse(code, filename=path)
    except Exception:
        return []

    results: list[tuple[str, str, str]] = []
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "FilterModule":
            for item in node.body:
                if isinstance(item, ast.FunctionDef) and item.name == "filters":
                    for fname, callname in _collect_filters_from_filters_method(item):
                        results.append((fname, callname, path))
    return results


def collect_defined_filters() -> list[dict[str, str]]:
    found: list[dict[str, str]] = []
    for path in _iter_files(py_only=True):
        if not _is_filter_plugins_dir(path):
            continue
        for filter_name, callable_name, fpath in _ast_collect_filters_from_file(path):
            found.append(
                {"filter": filter_name, "callable": callable_name, "file": fpath}
            )
    return found


# ---------------------------
# Usage detection
# ---------------------------


def _scan_filter_usage(
    definitions: list[dict[str, str]],
) -> dict[str, dict[str, bool]]:
    """Single-pass inverted scan: for every project file, check all filters at once.

    Complexity before (per-filter loop): O(N_filters * M_files * 4_regex). For this
    repo that is ~50 filters × ~5000 files × 4 patterns ≈ 1M regex calls.

    Complexity now (inverted): O(M_files * 2_master_regex) for Jinja, plus one
    combined regex per .py file for Python callables. ~10k regex calls total.

    The two master regexes use alternation over all filter names — ``bare_pat``
    matches ``| name`` anywhere (superset of the ``{{ … | name }}`` and
    ``{% … | name %}`` patterns the old code carried separately), while
    ``block_pat`` covers ``{% filter name %}`` and ``map_pat`` covers ``map('name')``.

    Returns:
      ``{filter_name: {"used_any": bool, "used_outside": bool}}``
    """
    def_file_by_name: dict[str, str] = {
        d["filter"]: os.path.realpath(d["file"]) for d in definitions
    }
    callable_to_filter = _callable_to_filter(definitions)
    jinja_pats, call_pat = _usage_patterns(definitions, callable_to_filter)
    state: dict[str, dict[str, bool]] = {
        d["filter"]: {"used_any": False, "used_outside": False} for d in definitions
    }

    for path in _iter_files(py_only=False):
        content = _read(path)
        if not content:
            continue
        path_real = os.path.realpath(path)
        is_test_path = "/tests/" in path or path.endswith("tests")
        for name in _matched_filters(
            path, content, jinja_pats, call_pat, callable_to_filter
        ):
            if path_real == def_file_by_name.get(name):
                continue
            state[name]["used_any"] = True
            if not is_test_path:
                state[name]["used_outside"] = True

    return state


def _callable_to_filter(definitions: list[dict[str, str]]) -> dict[str, str]:
    callable_to_filter: dict[str, str] = {}
    for d in definitions:
        c = d.get("callable")
        if c:
            callable_to_filter[c] = d["filter"]
    return callable_to_filter


def _usage_patterns(
    definitions: list[dict[str, str]], callable_to_filter: dict[str, str]
) -> tuple[list[re.Pattern], re.Pattern | None]:
    """Compile the master regexes over every filter and callable name.

    Args:
        definitions: the collected filter definitions.
        callable_to_filter: callable name to the filter it implements.

    Returns:
        The Jinja patterns, and the Python call pattern or None without callables.
    """
    name_alt = "(" + "|".join(re.escape(d["filter"]) for d in definitions) + ")"
    jinja_pats = [
        re.compile(r"\|\s*" + name_alt + r"\b"),
        re.compile(r"\{%\s*filter\s+" + name_alt + r"\b"),
        re.compile(r"""\bmap\(\s*['"]""" + name_alt + r"""['"]"""),
    ]
    if not callable_to_filter:
        return jinja_pats, None
    call_alt = "(" + "|".join(re.escape(c) for c in callable_to_filter) + ")"
    return jinja_pats, re.compile(r"\b" + call_alt + r"\s*\(")


def _matched_filters(
    path: str,
    content: str,
    jinja_pats: list[re.Pattern],
    call_pat: re.Pattern | None,
    callable_to_filter: dict[str, str],
) -> list[str]:
    """Name every filter one file uses, once per occurrence.

    Args:
        path: the file's path.
        content: the file's text.
        jinja_pats: the Jinja master regexes.
        call_pat: the Python call regex, None without callables.
        callable_to_filter: callable name to the filter it implements.
    """
    names = [m.group(1) for pat in jinja_pats for m in pat.finditer(content)]
    if call_pat is not None and path.endswith(".py"):
        names += [callable_to_filter[m.group(1)] for m in call_pat.finditer(content)]
    return names


class TestFilterDefinitionsAreUsed(unittest.TestCase):
    def test_every_defined_filter_is_used(self):
        definitions = collect_defined_filters()
        if not definitions:
            self.skipTest("No filters found under plugins/filter/.")

        state = _scan_filter_usage(definitions)

        unused = []
        for d in definitions:
            s = state[d["filter"]]
            if not s["used_any"]:
                unused.append(
                    (d["filter"], d["callable"], d["file"], "not used anywhere")
                )
            elif not s["used_outside"]:
                unused.append(
                    (d["filter"], d["callable"], d["file"], "only used in tests")
                )

        if unused:
            msg = ["The following filters are invalidly unused:"]
            for f, c, p, reason in sorted(unused):
                msg.append(
                    f"- '{f}' (callable '{c or 'unknown'}') defined in {p} → {reason}"
                )
            self.fail("\n".join(msg))


if __name__ == "__main__":
    unittest.main()
