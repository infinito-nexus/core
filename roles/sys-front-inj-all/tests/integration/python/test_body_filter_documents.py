from __future__ import annotations

import importlib
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

unit = importlib.import_module(
    "roles.sys-front-inj-all.tests.unit.python.templates.test_body_filter"
)

MARK = "<!--infinito-inj--><!--/infinito-inj-->"
HARNESS = r"""
local dir = arg[1]
local function hex(text)
    return (text:gsub(".", function(c) return ("%02x"):format(c:byte()) end))
end
local function find(subject, pattern, options)
    assert(options == "ijo", options)
    io.write(hex(pattern), " ", hex(subject), "\n")
    io.flush()
    local first, last = io.read("*l"):match("^(%d+) (%d+)$")
    return tonumber(first), tonumber(last)
end
local function sub(subject, pattern, replace, options)
    local first, last = find(subject, pattern, options)
    if not first then
        return subject, 0
    end
    if type(replace) == "function" then
        replace = replace({[0] = subject:sub(first, last)})
    end
    return subject:sub(1, first - 1) .. replace .. subject:sub(last + 1), 1
end
local page = assert(io.open(dir .. "/page", "rb"))
ngx = {
    ctx = {is_html = true},
    arg = {page:read("*a"), true},
    re = {find = find, sub = sub, gsub = sub},
    log = function(_, ...) error(table.concat({...})) end,
}
dofile(dir .. "/filter.lua")
io.write("page ", hex(ngx.arg[1]), "\n")
"""


def _served(page: str) -> str:
    """Args:
        page: the markup the application answers with.

    Returns:
        The markup the rendered body filter hands to the browser; ``re``
        answers its ``ngx.re`` calls.
    """
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        (work / "page").write_text(page, encoding="utf-8")
        (work / "harness.lua").write_text(HARNESS, encoding="utf-8")
        (work / "filter.lua").write_text(
            unit.render(f"x.{unit.PRIMARY}"), encoding="utf-8"
        )
        with subprocess.Popen(
            ["luajit", str(work / "harness.lua"), tmp],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
        ) as lua:
            for line in lua.stdout:
                pattern, _, subject = line.strip().partition(" ")
                if pattern == "page":
                    return bytes.fromhex(subject).decode()
                match = re.search(
                    bytes.fromhex(pattern), bytes.fromhex(subject), re.IGNORECASE
                )
                lua.stdin.write(
                    f"{match.start() + 1} {match.end()}\n" if match else "none\n"
                )
                lua.stdin.flush()
        raise AssertionError(f"luajit ended with {lua.returncode} and no page")


@unittest.skipUnless(shutil.which("luajit"), "luajit runs the rendered body filter")
class TestTheSnippetsReachEveryCompletePage(unittest.TestCase):
    def test_a_page_with_all_tags_gets_them_before_the_closing_tags(self) -> None:
        self.assertEqual(
            f"<!doctype html><html><head><title>a</title>{MARK}</head>"
            f"<body><p>b</p>{MARK}</body></html>",
            _served(
                "<!doctype html><html><head><title>a</title></head>"
                "<body><p>b</p></body></html>"
            ),
        )

    def test_a_page_without_head_and_body_tags_gets_both(self) -> None:
        self.assertEqual(
            f"<!doctype html>\n<html lang=en><head>{MARK}</head>\n"
            f"<title>404 Not Found</title>\n<h1>Not Found</h1>\n{MARK}</body>",
            _served(
                "<!doctype html>\n<html lang=en>\n"
                "<title>404 Not Found</title>\n<h1>Not Found</h1>\n"
            ),
        )

    def test_a_header_element_is_no_head(self) -> None:
        self.assertEqual(
            f"<!DOCTYPE html><head>{MARK}</head><header>a</header>{MARK}</body>",
            _served("<!DOCTYPE html><header>a</header>"),
        )

    def test_a_body_that_is_never_closed_gets_them(self) -> None:
        self.assertEqual(
            f"<!doctype html><body>\n{MARK}<p>a{MARK}</body>",
            _served("<!doctype html><body><p>a"),
        )

    def test_a_fragment_stays_as_it_is(self) -> None:
        fragment = "<div>a row the page loads later</div>"
        self.assertEqual(fragment, _served(fragment))


if __name__ == "__main__":
    unittest.main()
