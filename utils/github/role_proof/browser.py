from __future__ import annotations

import base64
import io
import json
import re
import xml.etree.ElementTree as ET
import zipfile
import zlib
from collections import Counter
from dataclasses import replace
from typing import TYPE_CHECKING

from utils.github.playwright_summary import _extract_records, _path_info
from utils.github.role_proof.model import (
    CANONICAL,
    FAILED,
    PASSED,
    SKIPPED,
    UNMARKED,
    BrowserRun,
    Counts,
)

if TYPE_CHECKING:
    from collections.abc import Container
    from pathlib import Path

JUNIT_FILE = "playwright-junit.xml"
HTML_FILE = "playwright-report/index.html"
_EMBEDDED = re.compile(r"data:application/zip;base64,(?P<data>[A-Za-z0-9+/=]+)")


def browser_runs(
    reports: Path, retried: Container[tuple[str, str]]
) -> dict[str, list[BrowserRun]]:
    """
    Args:
        reports: the folder a deploy row collected its browser reports in.
        retried: ``(role, pass)`` of every run a retry replaced.

    Returns:
        role -> its runs, one per network, variant and pass.
    """
    runs: dict[str, list[BrowserRun]] = {}
    for junit in sorted(reports.rglob(JUNIT_FILE)):
        folder, variant, named_pass = _path_info(junit)
        role, _, network = folder.partition("+")
        deploy_pass = named_pass or UNMARKED
        runs.setdefault(role, []).append(
            BrowserRun(
                network=network or CANONICAL,
                variant=int(variant) if variant.isdecimal() else None,
                deploy_pass=deploy_pass,
                retried=(role, deploy_pass) in retried,
                counts=_counts(junit),
            )
        )
    return runs


def _counts(junit: Path) -> Counts | None:
    try:
        root = ET.parse(junit).getroot()  # noqa: S314 - read on the runner of the row that wrote it; expat resolves no external entity
    except ET.ParseError:
        return None
    cases = _extract_records(root.findall(".//testcase"))
    found = Counter(status for _, status, _, _ in cases)
    counts = Counts(found[PASSED], found[FAILED], None, found[SKIPPED])
    flaky = _flaky(junit.parent / HTML_FILE)
    if type(flaky) is not int or not 0 <= flaky <= counts.passed:
        return counts
    return replace(counts, passed=counts.passed - flaky, flaky=flaky)


def _flaky(html: Path) -> object:
    """The JUnit report writes a flaky test as a passed one.

    Args:
        html: the HTML report; a run with spec secrets writes none, and a
            killed run leaves it cut.

    Returns:
        what the report names as the number of flaky tests, None when it names
        nothing.
    """
    if not html.is_file():
        return None
    text = html.read_text(
        encoding="utf-8", errors="replace"
    )  # nocheck: cache-read  one-shot read of a report outside the project tree
    embedded = _EMBEDDED.search(text)
    if embedded is None:
        return None
    try:
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(embedded["data"]))) as archive:
            return json.loads(archive.read("report.json"))["stats"]["flaky"]
    except (ValueError, KeyError, TypeError, zipfile.BadZipFile, zlib.error):
        return None
