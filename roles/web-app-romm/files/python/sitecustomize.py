"""Keep the accounts of RomM's services with the platform.

Environment:
    OIDC_ENABLED: ``true`` while SSO is on; only then the account rules apply.
    ROMM_ADMIN_USERNAME: the one account that signs in with a password under SSO.
    OIDC_CLAIM_ROLES: name of the claim that lists the groups of a person.
"""

from __future__ import annotations

import functools
import importlib.abc
import importlib.machinery
import os
import sys


class HiddenPlatforms:
    """Stand in for RomM's folder handler and name no platform folder.

    Args:
        handler: the folder handler that answers everything else.
    """

    def __init__(self, handler):
        self._handler = handler

    def __getattr__(self, name):
        return getattr(self._handler, name)

    async def get_platforms(self):
        """
        Returns:
            An empty list.
        """
        return []


class GuardFinder(importlib.abc.MetaPathFinder):
    """Run a guard on a module right after its import.

    Args:
        guards: ``{module name: callable that takes the module}``.
    """

    def __init__(self, guards):
        self._guards = guards

    def find_spec(self, fullname, path, target=None):
        """
        Args:
            fullname: name of the module to import.
            path: search path of its package.
            target: module object of a reload.

        Returns:
            The spec of a guarded module, None for every other module.
        """
        if fullname not in self._guards:
            return None
        spec = importlib.machinery.PathFinder.find_spec(fullname, path, target)
        load = spec.loader.exec_module

        def exec_module(module):
            load(module)
            self._guards[fullname](module)

        spec.loader.exec_module = exec_module
        return spec


def guard_accounts(module, local_username, group_claim):
    """Admit one local password, and read a missing group claim as no group.

    Args:
        module: RomM's ``handler.auth.base_handler``.
        local_username: the account that signs in with a password.
        group_claim: name of the claim that lists the groups.
    """
    find_user = module.AuthHandler.authenticate_user
    write_user = module.AuthHandler.apply_user_update
    read_claims = module.OpenIDHandler._with_userinfo_endpoint_claims

    def authenticate_user(self, username, password):
        user = find_user(self, username, password)
        if user is None or user.username != local_username:
            return None
        return user

    async def apply_user_update(self, user_id, data, *args, **kwargs):
        if "hashed_password" in data:
            raise module.HTTPException(
                status_code=403, detail="The platform manages the passwords."
            )
        await write_user(self, user_id, data, *args, **kwargs)

    async def with_group_claim(self, token, id_claims):
        return {group_claim: [], **await read_claims(self, token, id_claims)}

    module.AuthHandler.authenticate_user = authenticate_user
    module.AuthHandler.apply_user_update = apply_user_update
    module.OpenIDHandler._with_userinfo_endpoint_claims = with_group_claim


def guard_heartbeat(module):
    """Keep the platform folders out of the answer that needs no session.

    Args:
        module: RomM's ``endpoints.heartbeat``.
    """
    module.fs_platform_handler = HiddenPlatforms(module.fs_platform_handler)


def guards_of(environ):
    """
    Args:
        environ: the process environment.

    Returns:
        ``{module name: guard}`` of the modules to wrap.
    """
    guards = {"endpoints.heartbeat": guard_heartbeat}
    if environ["OIDC_ENABLED"] == "true":
        guards["handler.auth.base_handler"] = functools.partial(
            guard_accounts,
            local_username=environ["ROMM_ADMIN_USERNAME"],
            group_claim=environ["OIDC_CLAIM_ROLES"],
        )
    return guards


def install(environ):
    """
    Args:
        environ: the process environment.
    """
    sys.meta_path.insert(0, GuardFinder(guards_of(environ)))


if __name__ == "sitecustomize":
    install(os.environ)
