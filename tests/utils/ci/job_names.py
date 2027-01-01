"""Render CI deploy-job display names from their workflow source of truth.

Single point of truth for test fixtures so they cannot drift back to job
names GitHub never emits -- the bug that silently made ``--failed swarm`` a
no-op was masked by fixtures hand-typed as ``🐳 Compose web-app-x``, which no
real job is ever called.

Since the deploy modes collapsed into one workflow, a job's mode is no longer
in the workflow file name but in the row's own label, so the glyph prefix is
built here the same way ``utils.github.variant.axes`` builds it.
"""

from __future__ import annotations

import re

from cli.administration.deploy.ci import runs
from tests.utils import PROJECT_ROOT
from utils.cache.files import read_text
from utils.github.variant.axes import (
    ARCHITECTURES,
    DISTROS,
    FILESYSTEMS,
    LOCAL_GLYPH,
)
from utils.github.variant.migration import migration_glyph
from utils.github.variant.network import NETWORK_DEPLOY_MODES
from utils.github.variant.vpn import VPN_DEPLOY_MODES
from utils.modes import COMPOSE
from utils.networks.reachability import CLEARNET
from utils.roles.display import display_names
from utils.symbol_glossary import to_emoji

WORKFLOWS = PROJECT_ROOT / ".github" / "workflows"

DEPLOY_WORKFLOW = "call-test-deploy.yml"

_MODE_NAMES = {mode: COMPOSE if mode == "docker" else mode for mode in runs.MODES}

_NAME_RE = re.compile(r"name: (.+)$", re.MULTILINE)


def orchestrator_prefix(chunk: int = 0) -> str:
    """The caller path GitHub prepends to a chunk's nested deploy jobs."""
    return f"🎶 Orchestrate CI / test-deploy-chunk-{chunk} / "


def _template(job_id: str) -> str:
    block = re.search(
        rf"^  {job_id}:\n((?:    .*\n)+)",
        read_text(str(WORKFLOWS / DEPLOY_WORKFLOW)),
        re.MULTILINE,
    )
    assert block, f"job '{job_id}' not found in {DEPLOY_WORKFLOW}"
    name = _NAME_RE.search(block.group(1))
    assert name, f"no name: in job '{job_id}' of {DEPLOY_WORKFLOW}"
    return name.group(1).strip().strip('"').strip("'")


def row_label(
    mode: str,
    app: str,
    variant: str = "",
    *,
    network: str = CLEARNET,
    vpn: bool = False,
    distro: str = DISTROS[0],
    filesystem: str = FILESYSTEMS[0],
    architecture: str = ARCHITECTURES[0],
    migration: bool = False,
) -> str:
    """The ``matrix.label`` axes assigns to one row: mode glyph, network glyph
    on the modes that carry the network axis, mesh glyph on the modes that
    carry the mesh axis, distro, filesystem and architecture glyphs, the
    upgrade or fresh glyph, and the display name."""
    deploy_mode = _MODE_NAMES[mode]
    glyphs = to_emoji(deploy_mode)
    glyphs += to_emoji(network) if deploy_mode in NETWORK_DEPLOY_MODES else LOCAL_GLYPH
    glyphs += (
        to_emoji("vpn" if vpn else "direct")
        if deploy_mode in VPN_DEPLOY_MODES or deploy_mode == "compose"
        else ""
    )
    glyphs += to_emoji(distro) + to_emoji(filesystem) + to_emoji(architecture)
    glyphs += migration_glyph(migration)
    return f"{glyphs}{display_names().encode(app, variant)}"


def deploy_job_name(
    mode: str,
    app: str,
    variant: str = "",
    *,
    network: str = CLEARNET,
    vpn: bool = False,
    distro: str = DISTROS[0],
    filesystem: str = FILESYSTEMS[0],
    architecture: str = ARCHITECTURES[0],
    migration: bool = False,
    chunk: int = 0,
    orchestrated: bool = True,
) -> str:
    """The job display name GitHub emits for an ``app`` deploy in ``mode``.

    Args:
        mode: a status mode of ``runs.MODES``; compose is ``'docker'`` there.
        app: role id, e.g. ``'web-app-matomo'``.
        variant: the row's variant index, e.g. ``'0'`` (``''`` = none).
        network: the node network mode the row deploys in.
        distro: the distribution the row was assigned.
        filesystem: the docker data-root kind the row was assigned.
        architecture: the CPU architecture the row was assigned.
        migration: whether the row upgrades from its baseline release.
        chunk: chunk index, for the orchestrator prefix.
        orchestrated: include the ci-orchestrator caller prefix (real runs do).
    """
    rendered = _template("deploy").replace(
        "${{ matrix.label }}",
        row_label(
            mode,
            app,
            variant,
            network=network,
            vpn=vpn,
            distro=distro,
            filesystem=filesystem,
            architecture=architecture,
            migration=migration,
        ),
    )
    return (orchestrator_prefix(chunk) if orchestrated else "") + rendered
