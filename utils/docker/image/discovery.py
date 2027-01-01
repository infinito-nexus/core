from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from utils.cache.yaml import load_yaml_any as _load_yaml_cached
from utils.docker.image.architecture_tags import architecture_tags
from utils.docker.image.pin import pull_reference
from utils.roles import lifecycle
from utils.roles.custom import resolve_role_version
from utils.roles.mapping import ROLE_FILE_META_SERVICES
from utils.roles.meta_lookup import services_lifecycle

if TYPE_CHECKING:
    from collections.abc import Collection, Iterable, Iterator, Mapping
    from pathlib import Path

DOCKER_HUB_PREFIXES = (
    "docker.io/",
    "registry-1.docker.io/",
    "index.docker.io/",
)

_PRIVATE_HOST_SUFFIXES = (".local", ".localhost", ".internal")


@dataclass(frozen=True)
class ImageRef:
    """Role-declared container image reference.

    Attributes:
        role: e.g. ``svc-db-postgres``
        service: the path of the declaring block in ``meta/services.yml``,
            e.g. ``postgres``, or ``cache.multi_proxy`` for a block below an
            entity
        name: canonical image name without registry, e.g. ``postgis/postgis``
        version: e.g. ``17-3.5``
        source: full pull ref, e.g. ``docker.io/library/postgres:16``
        registry: source registry hostname, e.g. ``docker.io``, ``quay.io``
        source_file: file the ref was read from, role-relative for a role
            image and repository-relative for a ``runner`` image
        derived: the ref carries a ``version_variants`` suffix or an
            ``architecture_tags`` rewrite rather than the version the service
            declares, so it is a tag the mirror must carry but never a version
            an updater bumps
        architecture: the one architecture an ``architecture_tags`` ref is
            pulled on; empty for a ref every other architecture pulls
        mirrored: the public mirror carries a copy; ``False`` when the
            service declares ``mirror_policy: skip``

    """

    role: str
    service: str
    name: str
    version: str
    source: str
    registry: str = "docker.io"
    source_file: str = ROLE_FILE_META_SERVICES
    derived: bool = False
    architecture: str = ""
    mirrored: bool = True

    @property
    def entity(self) -> str:
        """The entity of ``meta/services.yml`` whose container runs the image."""
        return self.service.partition(".")[0]

    @property
    def addressable(self) -> str:
        """``name`` with its registry back in front, as a probe must ask for it.

        ``name`` is stripped of the registry so roles can be compared across
        sources. A probe that passes it on reaches docker.io, where an image
        published only on ghcr.io or quay.io does not exist, and reads the
        404 as an indeterminate answer.
        """
        return f"{self.registry}/{self.name}"


def load_yaml(path: Path) -> dict:
    obj = _load_yaml_cached(str(path), default_if_missing={}) or {}
    return obj if isinstance(obj, dict) else {}


def _detect_registry(image: str) -> str:
    """Return the normalised registry hostname for *image*.

    Implicit Docker Hub images (e.g. ``postgres``, ``postgis/postgis``) return
    ``"docker.io"``.
    """
    host = _registry_host(image)
    if host is None or f"{host}/" in DOCKER_HUB_PREFIXES:
        return "docker.io"
    return host


def _registry_host(image: str) -> str | None:
    """
    Args:
        image: an image reference, with or without registry, tag or digest.

    Returns:
        the registry host the reference names explicitly, ``None`` for an
        implicit Docker Hub reference such as ``postgres`` or ``postgis/postgis``.
    """
    first, slash, _rest = image.strip().partition("/")
    if slash and ("." in first or ":" in first or first == "localhost"):
        return first
    return None


def _strip_registry_prefix(image: str) -> str:
    """Remove the registry prefix (if any) from *image*, return bare reference."""
    image = image.strip()
    if _registry_host(image) is None:
        return image
    return image.split("/", 1)[1]


def is_docker_hub_image(image: str) -> bool:
    """Return True iff *image* is hosted on Docker Hub (kept for backward compat)."""
    return _detect_registry(image) == "docker.io"


def is_mirrorable_image(image: str) -> bool:
    """Return True for images from any supported public registry that we mirror."""
    image = image.strip()
    if not image:
        return False
    host = _detect_registry(image).lower()
    if ":" in host or host == "localhost" or host.endswith(_PRIVATE_HOST_SUFFIXES):
        return False
    return not host.replace(".", "").isdigit()


def normalize_docker_hub(image: str) -> str:
    """Remove Docker Hub registry prefix if present (backward compat)."""
    image = image.strip()
    for prefix in DOCKER_HUB_PREFIXES:
        if image.startswith(prefix):
            return image[len(prefix) :]
    return image


def split_name_and_suffix(image: str) -> tuple[str, str]:
    """
    Split image into base name and suffix:
      repo/name:tag   -> (repo/name, :tag)
      repo/name@sha.. -> (repo/name, @sha..)
      repo/name       -> (repo/name, "")
    """
    image = image.strip()

    if "@sha256:" in image:
        base, digest = image.split("@", 1)
        return base, f"@{digest}"

    last_slash = image.rfind("/")
    last_colon = image.rfind(":")
    if last_colon > last_slash:
        return image[:last_colon], image[last_colon:]

    return image, ""


def docker_hub_source(image: str, version: str) -> str:
    """Build canonical Docker Hub source ref for skopeo.

    postgres + 16         -> docker.io/library/postgres:16
    postgis/postgis + 17  -> docker.io/postgis/postgis:17
    """
    image = normalize_docker_hub(image)
    base, _suffix = split_name_and_suffix(image)

    if "/" not in base:
        base = f"library/{base}"

    return pull_reference(f"docker.io/{base}", version)


def image_source(image: str, version: str) -> str:
    """Full pull reference for skopeo (without the ``docker://`` scheme).

    Examples::

        postgres          + 16      -> docker.io/library/postgres:16
        postgis/postgis   + 17-3.5  -> docker.io/postgis/postgis:17-3.5
        quay.io/keycloak/keycloak + latest -> quay.io/keycloak/keycloak:latest
        ghcr.io/mastodon/mastodon + latest -> ghcr.io/mastodon/mastodon:latest
    """
    return pull_reference(source_name(image), version)


def source_name(image: str) -> str:
    """
    Args:
        image: an image reference, with or without registry, tag or digest.

    Returns:
        The pull reference of *image* without tag or digest, e.g.
        ``docker.io/library/postgres`` for ``postgres@sha256:...``.
    """
    registry = _detect_registry(image)
    base, _suffix = split_name_and_suffix(_strip_registry_prefix(image))

    if registry == "docker.io" and "/" not in base:
        base = f"library/{base}"

    return f"{registry}/{base}"


def canonical_image_name(image: str) -> str:
    """Canonical image name without registry and without tag/digest.

    Strips any known registry prefix so that the name can be used uniformly
    regardless of the source registry:

        quay.io/keycloak/keycloak -> keycloak/keycloak
        ghcr.io/mastodon/mastodon -> mastodon/mastodon
        docker.io/postgres        -> postgres
        postgres                  -> postgres
    """
    bare = _strip_registry_prefix(image)
    base, _suffix = split_name_and_suffix(bare)
    return base


def version_tags(version: str, variants: object) -> list[str]:
    """
    Args:
        version: the ``version`` a service declares.
        variants: the service's ``version_variants``, the suffixes its vars
            may append to *version*; anything but a list derives nothing.

    Returns:
        *version*, then every tag a non-blank suffix derives from it.
    """
    suffixes = variants if isinstance(variants, list) else []
    return [version, *(version + str(s) for s in suffixes if str(s).strip())]


def image_blocks(services: Mapping) -> Iterator[tuple[str, Mapping]]:
    """
    Args:
        services: the parsed ``meta/services.yml`` of a role.

    Returns:
        every entity, then every block below it that declares an ``image`` and
        a ``version`` of its own, each with its dotted path. An item of a list
        is no block: a list holds the images a test pulls.
    """
    for name, block in services.items():
        if not isinstance(block, dict):
            continue
        yield str(name), block
        for path, nested in image_blocks(block):
            if nested.get("image") and nested.get("version"):
                yield f"{name}.{path}", nested


def _skips_mirror(block: Mapping) -> bool:
    return str(block.get("mirror_policy")).strip().lower() == "skip"


def iter_role_images(repo_root: Path) -> Iterable[ImageRef]:
    """
    Args:
        repo_root: repository root that holds ``roles/``.

    Returns:
        :func:`iter_declared_images` without the roles whose lifecycle status
        lacks the ``image-mirror`` action in ``meta/lifecycle.yml``: the images
        the mirror carries and the vulnerability scan reads.
    """
    return _role_images(
        repo_root, lifecycle.load().without_action(lifecycle.IMAGE_MIRROR)
    )


def iter_declared_images(repo_root: Path) -> Iterable[ImageRef]:
    """
    Args:
        repo_root: repository root that holds ``roles/``.

    Returns:
        the images every role declares, whatever its lifecycle status.
    """
    return _role_images(repo_root, frozenset())


def _role_images(
    repo_root: Path, left_out: Collection[str | None]
) -> Iterable[ImageRef]:
    """
    Yield the ImageRef entries of the roles in ``repo_root``.

    Source: ``roles/**/meta/services.yml`` -> ``<entity>.{image,version}`` and
    the blocks below an entity that declare both, see :func:`image_blocks`.

    A role whose vars derive a further tag from ``version`` lists the suffixes
    under ``<entity>.version_variants``; each yields its own ref, because this
    function is the only enumeration the mirror sees and a tag it never emits
    can never be mirrored. ``<entity>.architecture_tags`` yields one ref per
    rewritten architecture the same way, carrying that architecture.

    See docs/contributing/artefact/image/origin.md for the full format reference.

    Args:
        repo_root: repository root that holds ``roles/``.
        left_out: the lifecycle statuses whose roles yield nothing.
    """
    roles_dir = (repo_root / "roles").resolve()

    for services_file in roles_dir.glob(f"**/{ROLE_FILE_META_SERVICES}"):
        role_name = services_file.parent.parent.name
        services = load_yaml(services_file)

        if not isinstance(services, dict):
            continue

        if services_lifecycle(services) in left_out:
            continue

        for service_name, service in image_blocks(services):
            image = str(service.get("image") or "").strip()
            version = resolve_role_version(
                str(service.get("version") or "").strip(), roles_dir
            )

            if not image or not version:
                continue

            if not is_mirrorable_image(image):
                continue

            entity = services[service_name.partition(".")[0]]
            mirrored = not _skips_mirror(
                service if "mirror_policy" in service else entity
            )

            for tag in version_tags(version, service.get("version_variants")):
                yield ImageRef(
                    role=role_name,
                    service=service_name,
                    name=canonical_image_name(image),
                    version=tag,
                    source=image_source(image, tag),
                    registry=_detect_registry(image),
                    source_file=ROLE_FILE_META_SERVICES,
                    derived=tag != version,
                    mirrored=mirrored,
                )

            tags = architecture_tags(version, service.get("architecture_tags"))
            for architecture, tag in sorted(tags.items()):
                yield ImageRef(
                    role=role_name,
                    service=service_name,
                    name=canonical_image_name(image),
                    version=tag,
                    source=image_source(image, tag),
                    registry=_detect_registry(image),
                    source_file=ROLE_FILE_META_SERVICES,
                    derived=True,
                    architecture=architecture,
                    mirrored=mirrored,
                )


def iter_mirrored_images(repo_root: Path) -> Iterable[ImageRef]:
    """
    Args:
        repo_root: repository root that holds ``roles/``.

    Returns:
        the role images the public mirror carries a copy of.
    """
    return (ref for ref in iter_role_images(repo_root) if ref.mirrored)


RUNNER_ROLE = "runner"
RUNNER_COMPOSE_FILES = ("compose.yml", "compose/infra.yml")
RUNNER_ENV_IMAGES = ("INFINITO_CACHE_PACKAGE_FRONTEND_INIT_IMAGE",)


def _runner_image(service: str, image: str, source_file: str) -> ImageRef | None:
    base, suffix = split_name_and_suffix(image)
    if not suffix.startswith(":") or not is_mirrorable_image(base):
        return None
    version = suffix[1:]
    return ImageRef(
        role=RUNNER_ROLE,
        service=service,
        name=canonical_image_name(base),
        version=version,
        source=image_source(base, version),
        registry=_detect_registry(base),
        source_file=source_file,
    )


def iter_compose_images(
    repo_root: Path, source_files: Iterable[str]
) -> Iterable[ImageRef]:
    """Args:
    repo_root: repository root the source files are relative to.
    source_files: repository-relative compose files. A file without a
        ``services`` mapping, and an ``image`` that interpolates a
        variable, carries no tag or is pinned by digest, yield nothing.
    """
    for source_file in source_files:
        services = load_yaml(repo_root / source_file).get("services")
        if not isinstance(services, dict):
            continue
        for service, spec in services.items():
            image = (
                str(spec.get("image") or "").strip() if isinstance(spec, dict) else ""
            )
            if not image or "${" in image:
                continue
            ref = _runner_image(str(service), image, source_file)
            if ref is not None:
                yield ref


def iter_runner_images(repo_root: Path) -> Iterable[ImageRef]:
    """Yield the images the CI runner pulls itself, outside every role.

    Args:
        repo_root: repository root holding the RUNNER_COMPOSE_FILES and
            ``default.env``. A compose ``image`` that interpolates a variable,
            carries no tag or is pinned by digest yields nothing.
    """
    from utils.env.parser import parse_static_env

    yield from iter_compose_images(repo_root, RUNNER_COMPOSE_FILES)

    declared = parse_static_env(repo_root / "default.env")
    for key in RUNNER_ENV_IMAGES:
        ref = _runner_image(key, declared[key], "default.env")
        if ref is not None:
            yield ref
