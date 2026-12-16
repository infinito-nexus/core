from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from cli.administration.roles.manifest import read_manifest
from cli.contributing.role.skeleton.manifest import Manifest as ApplicationManifest
from cli.contributing.role.skeleton.manifest import fields as application_fields
from cli.contributing.role.skeleton.manifest import validate as validate_application
from cli.meta.roles.services.called import categories_of
from utils.cache import PROJECT_ROOT
from utils.meta.scan import iter_role_dirs
from utils.roles.categories import (
    ROLE_NAME_PATTERN,
    categories_file,
    flatten_categories,
    load_categories_tree,
    role_category,
)
from utils.roles.custom import MANIFEST_FILE, PREFIX
from utils.roles.description import violations
from utils.roles.entity.name import entity_name
from utils.roles.mapping import (
    ROLE_TYPE_APPLICATION,
    ROLE_TYPE_TOOLING,
    ROLE_TYPE_USER,
    ROLE_TYPES,
)
from utils.roles.required_by_coverage import role_is_invokable
from utils.roles.type import is_user_role

TYPES = ROLE_TYPES
YEARS = (1970, 9999)
LICENSE_DIR = PROJECT_ROOT / "templates" / "roles" / "licenses"
LICENSE_SUFFIX = ".tmpl"
CORE_SLUG = "infinito-nexus/core"
CORE_REPOSITORY = f"https://github.com/{CORE_SLUG}"
APPLICATION_KEY = "application"
CORE_KEY = "core"
REQUIRED_BY_KEY = "required_by"
REQUIRED_BY_KINDS = ("categories", "roles")
DERIVED = ("name", "description")

_VERSION = re.compile(r"^v\d+\.\d+\.\d+$", re.ASCII)
_COMMIT = re.compile(r"^[0-9a-f]{40}$")
_OWNER = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9]|-(?=[A-Za-z0-9])){0,38}$")
_JINJA = re.compile(r"{{|{%|{#|\[\[|\[%|\[#")


@dataclass(frozen=True)
class Field:
    """
    Args:
        name: the manifest key; a dotted key names a key of a nested mapping.
        help: one sentence the caller shows next to the input.
        type: ``string``, ``integer`` or ``list`` (of strings).
        types: the role types the field belongs to.
        choices: the allowed values, when the field is a pick list.
    """

    name: str
    help: str
    type: str
    types: tuple[str, ...]
    choices: tuple[str, ...] | None = None

    def as_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "name": self.name,
            "help": self.help,
            "type": self.type,
            "types": list(self.types),
        }
        if self.choices is not None:
            out["choices"] = list(self.choices)
        return out


@dataclass(frozen=True)
class Core:
    """
    Args:
        repository: the core repository URL.
        version: the release tag ``vX.Y.Z``.
        commit: the 40-hex commit the tag points at.
    """

    repository: str
    version: str
    commit: str


@dataclass(frozen=True)
class Manifest:
    """
    Args:
        role: the full role name, category prefix included.
        type: the role type of :mod:`utils.roles.mapping`.
        description: ``galaxy_info.description`` of the role.
        license: SPDX id of the repository licence.
        maintainer: GitHub user or organisation owning the repository.
        year: copyright year of the licence notice.
        required_by: the categories and roles that need a role of a
            non-invokable category; empty for an invokable one.
        core: the core release the repository targets.
        application: the skeleton manifest of an ``application`` role;
            ``None`` for every other type.
    """

    role: str
    type: str
    description: str
    license: str
    maintainer: str
    year: int
    required_by: dict[str, list[str]]
    core: Core
    application: ApplicationManifest | None


def licenses() -> tuple[str, ...]:
    return tuple(
        sorted(path.name.removesuffix(LICENSE_SUFFIX) for path in LICENSE_DIR.iterdir())
    )


def fields() -> tuple[Field, ...]:
    return (
        Field(
            "role",
            "Full role name: a category path of meta/categories.yml, a dash and "
            f"the role's own name, e.g. web-app-notes or svc-db-notes; {PREFIX}* "
            "is deprecated.",
            "string",
            TYPES,
        ),
        Field(
            "type",
            "Role type of utils/roles/mapping.py the repository renders.",
            "string",
            TYPES,
            choices=TYPES,
        ),
        Field(
            "description",
            "Noun phrase saying what the role provides, not starting with a verb, "
            "no trailing period.",
            "string",
            TYPES,
        ),
        Field(
            "license",
            "SPDX id of the repository licence; mandatory, no default.",
            "string",
            TYPES,
            choices=licenses(),
        ),
        Field(
            "maintainer",
            "GitHub user or organisation that owns the repository.",
            "string",
            TYPES,
        ),
        *_pin_fields(),
    )


def _pin_fields() -> tuple[Field, ...]:
    return (
        Field(
            "year",
            f"Copyright year of the licence notice, {YEARS[0]} to {YEARS[1]}.",
            "integer",
            TYPES,
        ),
        *(
            Field(
                f"{REQUIRED_BY_KEY}.{kind}",
                f"The {kind} that need this role: category paths of "
                "meta/categories.yml or full role names. A role of a "
                "non-invokable category needs at least one entry over both "
                "lists; an invokable role takes none.",
                "list",
                TYPES,
            )
            for kind in REQUIRED_BY_KINDS
        ),
        Field(
            f"{CORE_KEY}.repository",
            "Repository of Infinito.Nexus core whose release the role targets.",
            "string",
            TYPES,
            choices=(CORE_REPOSITORY,),
        ),
        Field(
            f"{CORE_KEY}.version",
            "Core release tag the role targets, vX.Y.Z.",
            "string",
            TYPES,
        ),
        Field(
            f"{CORE_KEY}.commit",
            "Full 40-hex commit the core release tag points at.",
            "string",
            TYPES,
        ),
    )


def schema() -> list[dict[str, Any]]:
    """
    Returns:
        The repository-level fields, then the skeleton fields of an
        ``application`` role under ``application.<name>``, without the
        ones the repository derives.
    """
    out = [item.as_json() for item in fields()]
    out.extend(
        {
            **item.as_json(),
            "name": f"{APPLICATION_KEY}.{item.name}",
            "types": [ROLE_TYPE_APPLICATION],
        }
        for item in application_fields()
        if item.name not in DERIVED
    )
    return out


def _text(data: dict[str, Any], key: str, errors: list[str]) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        errors.append(f"{key}: required non-empty string")
        return ""
    if "\n" in value or "\r" in value or _JINJA.search(value):
        errors.append(f"{key}: must be a single line without template delimiters")
        return ""
    return value.strip()


def _role(data: dict[str, Any], errors: list[str]) -> str:
    value = data.get("role")
    if not isinstance(value, str) or not ROLE_NAME_PATTERN.fullmatch(value):
        errors.append(f"role: must match {ROLE_NAME_PATTERN.pattern}, got {value!r}")
        return ""
    if value.startswith(PREFIX):
        errors.append(
            f"role: the {PREFIX}* prefix is deprecated; name the role after its "
            f"category instead, e.g. web-app-{value.removeprefix(PREFIX)}"
        )
        return ""
    if not role_category(value):
        errors.append(
            f"role: {value!r} does not extend a category path of "
            "meta/categories.yml by a dash and a name, e.g. web-app-<name>"
        )
        return ""
    return value


def _type(data: dict[str, Any], role: str, errors: list[str]) -> str:
    value = data.get("type")
    if value not in TYPES:
        errors.append(f"type: must be one of {', '.join(TYPES)}, got {value!r}")
        return ""
    if role and value == ROLE_TYPE_USER and not is_user_role(role):
        errors.append(
            f"type: {ROLE_TYPE_USER} needs a role named user-<name>, the name core "
            f"derives that type from; got {role!r}"
        )
        return ""
    if role and value == ROLE_TYPE_TOOLING and is_user_role(role):
        errors.append(
            f"type: {role!r} is a user role by name; pick type {ROLE_TYPE_USER} "
            "or another category"
        )
        return ""
    return value


def required_by_categories() -> set[str]:
    """
    Returns:
        Every category path of ``meta/categories.yml`` that
        :func:`cli.meta.roles.services.called.categories_of` can derive
        from a deployed role, so the run-log verifier can match it.
    """
    paths = flatten_categories(load_categories_tree(categories_file()))
    return {path for path in paths if path in categories_of(path)}


def required_by_roles() -> set[str]:
    """
    Returns:
        Every role directory of core plus every role the official registry
        lists, pulled or not.
    """
    registry, _ = read_manifest(PROJECT_ROOT / MANIFEST_FILE, PROJECT_ROOT / "roles")
    return {role_dir.name for role_dir in iter_role_dirs()} | registry.listed


def _required_by_errors(kind: str, items: list[str]) -> list[str]:
    known = required_by_categories() if kind == "categories" else required_by_roles()
    return [
        f"{REQUIRED_BY_KEY}.{kind}: {item!r} is not among the {kind} core knows"
        for item in items
        if item not in known
    ]


def _required_by(
    data: dict[str, Any], role: str, errors: list[str]
) -> dict[str, list[str]]:
    if not role:
        return {}
    value = data.get(REQUIRED_BY_KEY)
    if role_is_invokable(role):
        if REQUIRED_BY_KEY in data:
            errors.append(
                f"{REQUIRED_BY_KEY}: only for a role of a non-invokable category; "
                f"{role!r} is invokable"
            )
        return {}
    if not isinstance(value, dict):
        errors.append(
            f"{REQUIRED_BY_KEY}: required for {role!r}, whose category is not "
            "invokable: a mapping of the categories and roles that need it"
        )
        return {}
    errors.extend(
        f"{REQUIRED_BY_KEY}.{key}: unknown field"
        for key in value
        if key not in REQUIRED_BY_KINDS
    )
    out = {
        kind: items
        for kind in REQUIRED_BY_KINDS
        if (items := _required_by_list(value, kind, errors))
    }
    if not out:
        errors.append(f"{REQUIRED_BY_KEY}: names neither a category nor a role")
    return out


def _required_by_list(value: dict[str, Any], kind: str, errors: list[str]) -> list[str]:
    items = value.get(kind, [])
    if not isinstance(items, list) or not all(isinstance(i, str) for i in items):
        errors.append(f"{REQUIRED_BY_KEY}.{kind}: must be a list of names")
        return []
    errors.extend(_required_by_errors(kind, items))
    return list(items)


def _year(data: dict[str, Any], errors: list[str]) -> int:
    value = data.get("year")
    if (
        isinstance(value, bool)
        or not isinstance(value, int)
        or not YEARS[0] <= value <= YEARS[1]
    ):
        errors.append(
            f"year: required integer from {YEARS[0]} to {YEARS[1]}, got {value!r}"
        )
        return 0
    return value


def _description(data: dict[str, Any], errors: list[str]) -> str:
    value = _text(data, "description", errors)
    problems = violations(value) if value else []
    errors.extend(f"description: {problem}" for problem in problems)
    return "" if problems else value


def _license(data: dict[str, Any], errors: list[str]) -> str:
    supported = licenses()
    value = data.get("license")
    if value in supported:
        return value
    if value is None:
        errors.append(
            "license: required, the SPDX id of the repository licence; "
            f"supported: {', '.join(supported)}"
        )
    else:
        errors.append(
            f"license: {value!r} is not supported; supported: {', '.join(supported)}"
        )
    return ""


def _maintainer(data: dict[str, Any], errors: list[str]) -> str:
    value = data.get("maintainer")
    if not isinstance(value, str) or not _OWNER.fullmatch(value):
        errors.append(
            f"maintainer: must be a GitHub user or organisation name, got {value!r}"
        )
        return ""
    return value


def _core(data: dict[str, Any], errors: list[str]) -> Core:
    value = data.get(CORE_KEY)
    if not isinstance(value, dict):
        errors.append(f"{CORE_KEY}: required mapping of repository, version and commit")
        return Core("", "", "")
    errors.extend(
        f"{CORE_KEY}.{key}: unknown field"
        for key in value
        if key not in ("repository", "version", "commit")
    )
    repository = value.get("repository")
    if repository != CORE_REPOSITORY:
        errors.append(
            f"{CORE_KEY}.repository: must be {CORE_REPOSITORY}, the repository the "
            f"verify caller runs, got {repository!r}"
        )
    version = value.get("version")
    if not isinstance(version, str) or not _VERSION.fullmatch(version):
        errors.append(
            f"{CORE_KEY}.version: must be a release tag vX.Y.Z, got {version!r}"
        )
    commit = value.get("commit")
    if not isinstance(commit, str) or not _COMMIT.fullmatch(commit):
        errors.append(
            f"{CORE_KEY}.commit: must be a full 40-hex lower-case commit, got {commit!r}"
        )
    return Core(str(repository), str(version), str(commit))


def _scoped(problem: str, entity: str) -> str:
    key, _, rest = problem.partition(":")
    if key == "name":
        return f"role: entity name {entity!r}:{rest}"
    return f"{APPLICATION_KEY}.{problem}"


def _application(
    data: dict[str, Any],
    role_type: str,
    role: str,
    description: str,
    errors: list[str],
) -> ApplicationManifest | None:
    if role_type != ROLE_TYPE_APPLICATION:
        if APPLICATION_KEY in data:
            errors.append(f"{APPLICATION_KEY}: only for type {ROLE_TYPE_APPLICATION}")
        return None
    value = data.get(APPLICATION_KEY)
    if not isinstance(value, dict):
        errors.append(
            f"{APPLICATION_KEY}: required mapping of the {APPLICATION_KEY}.* "
            "fields the schema lists"
        )
        return None
    errors.extend(
        f"{APPLICATION_KEY}.{key}: derived from the repository manifest; leave it out"
        for key in DERIVED
        if key in value
    )
    if not role or not description:
        return None
    entity = entity_name(role)
    manifest, problems = validate_application(
        {**value, "name": entity, "description": description}
    )
    errors.extend(_scoped(problem, entity) for problem in problems)
    return manifest


def validate(data: Any) -> tuple[Manifest | None, list[str]]:
    """
    Args:
        data: the manifest as parsed from JSON or YAML.

    Returns:
        The manifest and an empty list, or ``None`` and one ``<field>: <problem>``
        line per error.
    """
    if not isinstance(data, dict):
        return None, ["manifest: must be a mapping of the fields the schema lists"]
    errors: list[str] = []
    known = {item.name.split(".")[0] for item in fields()} | {APPLICATION_KEY}
    errors.extend(f"{key}: unknown field" for key in data if key not in known)
    role = _role(data, errors)
    role_type = _type(data, role, errors)
    description = _description(data, errors)
    manifest = Manifest(
        role=role,
        type=role_type,
        description=description,
        license=_license(data, errors),
        maintainer=_maintainer(data, errors),
        year=_year(data, errors),
        required_by=_required_by(data, role, errors),
        core=_core(data, errors),
        application=_application(data, role_type, role, description, errors),
    )
    return (None, errors) if errors else (manifest, [])
