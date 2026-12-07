from __future__ import annotations

import html
import re

DISTRIBUTION_FACTS = frozenset(
    {
        "running",
        "job",
        "dstate",
        "error",
        "ui_id",
        "ui_version",
        "installed_version",
        "installed_valid",
    }
)


def xwiki_extension_status(raw: str, version: str = "") -> int:
    """
    Parse the output of the Groovy CheckExtension page.

    - Strips HTML tags and entities (&nbsp;)

    Args:
        raw: Raw HTTP body from the checker page.
        version: The pinned version; empty accepts any installed version.

    Returns:
        200 if installed in the pinned version, otherwise 404.
    """
    if raw is None:
        return 404

    text = re.sub(r"<[^>]+>", "", str(raw))
    text = text.replace("&nbsp;", " ").replace("\u00a0", " ")
    text = text.strip()

    suffix = f"::{version}" if version else ""
    if text.startswith("INSTALLED::") and text.endswith(suffix):
        return 200
    return 404


def _page_text(raw) -> str:
    text = re.sub(r"<[^>]+>", "", str(raw or ""))
    return html.unescape(text).replace(" ", " ").strip()


def xwiki_distribution_verdict(raw: str) -> str:
    """
    Decide from the CheckDistribution page whether content steps may run.

    Args:
        raw: Raw HTTP body of the checker page.

    Returns:
        ``DONE`` when the distribution job ended and its default UI is
        installed and valid, ``BUSY: <reason>`` while it runs, else
        ``FAILED: <reason>``.
    """
    text = _page_text(raw)
    match = re.search(r"DISTRIBUTION::(\S.*)", text)
    if not match:
        return f"FAILED: unexpected checker answer: {text[:200]}"
    facts = dict(
        part.split("=", 1) for part in match.group(1).split(";") if "=" in part
    )
    if facts.get("exception"):
        return f"FAILED: checker raised {facts['exception']}"
    missing = sorted(DISTRIBUTION_FACTS - facts.keys())
    if missing:
        return f"FAILED: checker answer lacks {', '.join(missing)}"
    ui_id = facts["ui_id"]
    installed = facts["installed_version"]
    if facts["running"] == "true":
        return f"BUSY: job {facts['job']}"
    if facts["job"] == "WAITING":
        return "FAILED: the distribution job waits for an answer"
    if facts["error"]:
        return f"FAILED: the distribution job failed: {facts['error']}"
    if not ui_id:
        return "DONE"
    if not installed:
        return f"FAILED: default UI {ui_id} is not installed"
    if installed != facts["ui_version"]:
        return (
            f"FAILED: default UI {ui_id} is on {installed}, "
            f"wanted {facts['ui_version']}"
        )
    if facts["installed_valid"] != "true":
        return f"FAILED: default UI {ui_id} is installed but invalid"
    return "DONE"


def _is_truthy(value) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("true", "1", "yes", "on")


def xwiki_enabled_install_items(addons: dict) -> list:
    """Build the extension installer list from the meta/addons/ map.

    Selects the enabled addons (the loader-normalised ``enabled`` value may be a
    real bool or a rendered Jinja string) and maps each to the installer's
    ``{id, version}`` shape, where the upstream Maven coordinate is carried
    under ``config.id`` and the version pin lives at the top-level ``version``.

    Args:
        addons: The resolved ``applications.web-app-xwiki.addons`` map.

    Returns:
        A list of ``{"id": <maven-coordinate>, "version": <pin>}`` dicts.
    """
    items = []
    for spec in (addons or {}).values():
        if not isinstance(spec, dict) or not _is_truthy(spec.get("enabled")):
            continue
        config = spec.get("config") or {}
        items.append(
            {
                "id": config.get("id", ""),
                "version": spec.get("version", ""),
            }
        )
    return items


class FilterModule:
    """Custom filters for XWiki helpers."""

    def filters(self):
        return {
            "xwiki_extension_status": xwiki_extension_status,
            "xwiki_distribution_verdict": xwiki_distribution_verdict,
            "xwiki_enabled_install_items": xwiki_enabled_install_items,
        }
