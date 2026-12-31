#!/usr/bin/env python3
"""Install a package by its logical id from the meta/packages.yml registry.

The registry owns every distro mapping and every acquisition path, so a
role states what it needs and never how to get it::

    - name: "📦 Install the userspace NFS server"
      package_install:
        id: nfs-ganesha

    - name: "📦 Install the storage stack"
      package_install:
        id:
          - nfs-ganesha
          - libntirpc

Distribution repositories, the AUR, COPR, PPA and source builds all run
through here, including the unprivileged build environment the AUR needs.
:mod:`utils.packages.plan` decides which module calls that takes; this
plugin only executes them. Ids whose plans only call the host's package
manager share one call, so a long list costs one transaction, and
:mod:`utils.packages.installed` skips that call when the host's package
database already shows every name in the requested state.

An entry with ``version`` is compared with the installed version first, so the
host decides which calls it takes (:mod:`utils.packages.pin_run`). A
source with a ``fingerprint`` is registered only after its key file passed
:mod:`plugins.filter.pinned_openpgp_key`.

Args:
    id: logical package id, or a list of ids, each declared either in the
        calling role's own meta/packages.yml or in the shared root
        meta/packages.yml.
    state: ``present`` (default) or ``absent``.
"""

from __future__ import annotations

import time
from dataclasses import replace
from typing import Any

from ansible.errors import AnsibleActionFail, AnsibleError, AnsibleFilterError
from ansible.module_utils.parsing.convert_bool import boolean
from ansible.plugins.action import ActionBase
from ansible.template import trust_as_template

from plugins.filter.pinned_openpgp_key import pinned_openpgp_key
from utils.packages.calls import (
    COPY,
    GENERIC_PACKAGE,
    MANAGER_ARGS,
    PACMAN_REFRESH,
    STATE_ABSENT,
    STATE_PRESENT,
    STATES,
    ModuleCall,
    write_call,
)
from utils.packages.facts import distribution_and_family, read_fact
from utils.packages.installed import deb_reached, query_argv, state_holds
from utils.packages.outcome import aggregate, failure_message, index_is_stale
from utils.packages.pin import (
    PINNED_PACKAGE,
    Pin,
    PinError,
    is_expression,
    version_fault,
)
from utils.packages.pin_hosts import host_package
from utils.packages.pin_run import PinRun
from utils.packages.plan import (
    HOST_ARCHITECTURE_VAR,
    build_plan,
    ensure_published,
    is_pinned,
    merge_plans,
)
from utils.packages.registry import build_registry, project_root_from_env, resolve
from utils.packages.schema import (
    ROLE_FILE_META_PACKAGES,
    PackageSpec,
    PackagesShapeError,
)
from utils.packages.signed_source import (
    FINGERPRINT,
    SIGNING_KEY,
    fetch_call,
    stored_text,
    unanswered,
)


class ActionModule(ActionBase):
    def run(
        self, tmp: Any = None, task_vars: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        super().run(tmp, task_vars)
        task_vars = task_vars or {}

        state = self._state()
        facts = self._target_facts(task_vars)
        distribution, os_family = distribution_and_family(facts)
        if not distribution:
            raise AnsibleActionFail(
                "package_install needs gathered facts; ansible_facts.distribution "
                "and ansible_facts.os_family must both be set."
            )

        package_ids = self._package_ids()
        registry = self._registry()
        role = self._role()
        kernel = read_fact(facts, "architecture")
        by_kernel = dict(task_vars.get(HOST_ARCHITECTURE_VAR) or {})

        plans: list[list[ModuleCall]] = []
        skipped: list[str] = []

        for package_id in package_ids:
            spec = self._spec_for(registry, package_id, distribution, os_family, role)
            if state == STATE_PRESENT:
                try:
                    ensure_published(package_id, distribution, kernel, by_kernel, spec)
                except ValueError as exc:
                    raise AnsibleActionFail(str(exc)) from exc
            plan = self._plan_for(spec, state, os_family)
            if not plan:
                skipped.append(package_id)
                continue
            plans.append(plan)

        return aggregate(
            self._run_plans(plans, task_vars, facts), skipped, distribution
        )

    def _run_plans(
        self,
        plans: list[list[ModuleCall]],
        task_vars: dict[str, Any],
        facts: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Run every plan, but nothing after a pinned one that failed."""
        results: list[dict[str, Any]] = []
        for plan in merge_plans(plans):
            results.extend(self._run_plan(plan, task_vars, facts))
            if is_pinned(plan) and any(result.get("failed") for result in results):
                break
        return results

    def _plan_for(
        self, spec: PackageSpec, state: str, os_family: str
    ) -> list[ModuleCall]:
        if state == STATE_PRESENT and spec.version is not None:
            spec = self._rendered_pin(spec, os_family)
        try:
            return build_plan(spec, state)
        except ValueError as exc:
            raise AnsibleActionFail(str(exc)) from exc

    def _rendered_pin(self, spec: PackageSpec, os_family: str) -> PackageSpec:
        """
        Raises:
            AnsibleActionFail: a value renders to something that cannot be
                pinned. Raised before any package of the task is touched.
        """
        names = ", ".join(spec.names)
        version = self._rendered(spec.version)
        fault = version_fault(os_family, version)
        if fault:
            raise AnsibleActionFail(f"{names}: {fault}")
        try:
            allow_downgrade = boolean(self._rendered(spec.allow_downgrade))
        except TypeError as exc:
            raise AnsibleActionFail(f"{names}: allow_downgrade: {exc}") from exc
        return replace(spec, version=version, allow_downgrade=allow_downgrade)

    def _rendered(self, value: Any) -> Any:
        if not is_expression(value):
            return value
        return self._templar.template(trust_as_template(value))

    def _run_plan(
        self,
        plan: list[ModuleCall],
        task_vars: dict[str, Any],
        facts: dict[str, Any],
    ) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        for call in plan:
            results.extend(self._run_call(call, task_vars, facts))
            if any(result.get("failed") for result in results):
                break
        return results

    def _run_call(
        self, call: ModuleCall, task_vars: dict[str, Any], facts: dict[str, Any]
    ) -> list[dict[str, Any]]:
        if call.module == PINNED_PACKAGE:
            return self._run_pinned(call, task_vars, facts)
        if call.module == SIGNING_KEY:
            return self._run_signing_key(call, task_vars, facts)
        return [self._attempt(call, task_vars, facts)]

    def _run_pinned(
        self, call: ModuleCall, task_vars: dict[str, Any], facts: dict[str, Any]
    ) -> list[dict[str, Any]]:
        run = PinRun(
            read=lambda name: host_package(
                name,
                read_fact(facts, "pkg_mgr"),
                lambda argv: self._query(argv, task_vars, in_check_mode=True),
            ),
            run=lambda calls: self._run_plan(calls, task_vars, facts),
            check_mode=bool(self._task.check_mode),
        )
        names = tuple(call.args["name"])
        try:
            if call.args["state"] == STATE_ABSENT:
                return run.remove(names)
            return run.install(
                Pin(names, call.args["version"], call.args["allow_downgrade"])
            )
        except PinError as exc:
            return [{"failed": True, "msg": str(exc), "module": call.module}]

    def _run_signing_key(
        self, call: ModuleCall, task_vars: dict[str, Any], facts: dict[str, Any]
    ) -> list[dict[str, Any]]:
        """Write the source's key once it is proven to be the declared one."""
        url, fingerprint, dest = (call.args[k] for k in ("url", FINGERPRINT, "dest"))
        fetched = self._attempt(fetch_call(url), task_vars, facts)
        if unanswered(fetched):
            key = self._stored_key(dest, fingerprint, task_vars)
            if key is None:
                return [fetched]
            if fetched.get("failed"):
                self._display.warning(
                    f"{url}: {failure_message(fetched)}. The key on the host stays in use."
                )
        elif fetched.get("failed"):
            return [fetched]
        else:
            try:
                key = pinned_openpgp_key(str(fetched.get("content")), fingerprint)
            except AnsibleFilterError as exc:
                msg = f"{url}: {exc}"
                return [{"failed": True, "msg": msg, "module": call.module}]
        return [self._attempt(write_call(dest, key), task_vars, facts)]

    def _stored_key(
        self, path: str, fingerprint: str, task_vars: dict[str, Any]
    ) -> str | None:
        stored = stored_text(
            self._execute_module(
                module_name="ansible.builtin.slurp",
                module_args={"src": path},
                task_vars=task_vars,
            )
        )
        if stored is None:
            return None
        try:
            return pinned_openpgp_key(stored, fingerprint)
        except AnsibleFilterError:
            return None

    def _attempt(
        self, call: ModuleCall, task_vars: dict[str, Any], facts: dict[str, Any]
    ) -> dict[str, Any]:
        """Run *call* once, or up to its retry policy while it keeps
        failing. Returns the last result, tagged with the module that
        produced it. A call whose state the host already holds does not
        run at all."""
        if self._state_holds(call, task_vars, facts):
            return {
                "changed": False,
                "msg": f"{', '.join(call.args['name'])} already {call.args['state']}",
                "module": call.module,
            }
        reached = deb_reached(call, lambda argv: self._query(argv, task_vars))
        if reached is not None:
            return {"changed": False, "msg": reached, "module": call.module}
        if call.retry is None:
            return self._tagged(call, task_vars, facts)
        result: dict[str, Any] = {}
        for attempt in range(1, call.retry.attempts + 1):
            result = self._tagged(call, task_vars, facts)
            if not result.get("failed"):
                return result
            if attempt < call.retry.attempts:
                time.sleep(call.retry.seconds)
                if index_is_stale(result):
                    self._execute(PACMAN_REFRESH, task_vars, facts)
        return result

    def _state_holds(
        self, call: ModuleCall, task_vars: dict[str, Any], facts: dict[str, Any]
    ) -> bool:
        pkg_mgr = read_fact(facts, "pkg_mgr")
        argv = query_argv(call, pkg_mgr)
        if argv is None:
            return False
        return state_holds(call, pkg_mgr, self._query(argv, task_vars))

    def _query(
        self, argv: list[str], task_vars: dict[str, Any], in_check_mode: bool = False
    ) -> dict[str, Any]:
        """
        Args:
            argv: a command that only reads.
            task_vars: the task's variables.
            in_check_mode: whether check mode runs the command too instead of
                skipping it, which a pinned package needs to refuse a downgrade.
        """
        check_mode = self._task.check_mode
        self._task.check_mode = check_mode and not in_check_mode
        try:
            return self._execute_module(
                module_name="ansible.builtin.command",
                module_args={"argv": argv, "expand_argument_vars": False},
                task_vars=task_vars,
            )
        except AnsibleError:
            return {}
        finally:
            self._task.check_mode = check_mode

    def _tagged(
        self, call: ModuleCall, task_vars: dict[str, Any], facts: dict[str, Any]
    ) -> dict[str, Any]:
        result = self._execute(call, task_vars, facts)
        result["module"] = call.module
        return result

    def _execute(
        self, call: ModuleCall, task_vars: dict[str, Any], facts: dict[str, Any]
    ) -> dict[str, Any]:
        args = {k: v for k, v in call.args.items() if v is not None}
        module = self._module_name(call, facts)
        if call.module == GENERIC_PACKAGE:
            args.update(MANAGER_ARGS.get(module, {}))
        if call.module == COPY:
            return self._copy(args, task_vars)
        if not call.become_user:
            return self._execute_module(
                module_name=module, module_args=args, task_vars=task_vars
            )

        become = self._connection.become
        if become is None:
            raise AnsibleActionFail(
                f"package_install must escalate to '{call.become_user}' to build "
                "this package, but the task runs without become."
            )
        previous = become.get_option("become_user")
        awaited = become.prompt, become.success, become._id
        become.set_option("become_user", call.become_user)
        try:
            return self._execute_module(
                module_name=module, module_args=args, task_vars=task_vars
            )
        finally:
            become.set_option("become_user", previous)
            become.prompt, become.success, become._id = awaited

    def _copy(self, args: dict[str, Any], task_vars: dict[str, Any]) -> dict[str, Any]:
        """Run the copy action, the module alone takes no ``content``."""
        task = self._task.copy()
        task.args = args
        action = self._shared_loader_obj.action_loader.get(
            "ansible.legacy.copy",
            task=task,
            connection=self._connection,
            play_context=self._play_context,
            loader=self._loader,
            templar=self._templar,
            shared_loader_obj=self._shared_loader_obj,
        )
        return action.run(task_vars=task_vars)

    def _module_name(self, call: ModuleCall, facts: dict[str, Any]) -> str:
        if call.module != GENERIC_PACKAGE:
            return call.module
        pkg_mgr = read_fact(facts, "pkg_mgr")
        if not pkg_mgr:
            raise AnsibleActionFail(
                "package_install needs ansible_facts.pkg_mgr to choose a package "
                "manager module; gather facts before installing."
            )
        return pkg_mgr

    def _target_facts(self, task_vars: dict[str, Any]) -> dict[str, Any]:
        """Facts of the host the package modules will actually run on.

        Under ``delegate_to`` task_vars still carries the INVENTORY host's
        facts, so a fedora node delegating to a Debian controller resolves the
        RedHat mapping and then runs ``dnf`` on a machine that has none. The
        delegation target is asked directly instead.
        """
        delegate = getattr(self._task, "delegate_to", None)
        if not delegate or delegate == task_vars.get("inventory_hostname"):
            return task_vars.get("ansible_facts") or {}

        result = self._execute_module(
            module_name="ansible.builtin.setup",
            module_args={
                "gather_subset": ["!all", "!min", "distribution", "pkg_mgr", "platform"]
            },
            task_vars=task_vars,
        )
        if result.get("failed"):
            raise AnsibleActionFail(
                f"package_install could not gather facts from the delegation "
                f"target '{delegate}': {result.get('msg', 'setup failed')}"
            )
        return result.get("ansible_facts") or {}

    def _role(self) -> str | None:
        role = getattr(self._task, "_role", None)
        return str(role.get_name(include_role_fqcn=False)) if role is not None else None

    def _registry(self):
        try:
            return build_registry(project_root_from_env())
        except PackagesShapeError as exc:
            raise AnsibleActionFail(str(exc)) from exc

    def _state(self) -> str:
        state = str(self._task.args.get("state", STATE_PRESENT)).strip()
        if state not in STATES:
            raise AnsibleActionFail(
                f"package_install state {state!r} is not one of {STATES}."
            )
        return state

    def _package_ids(self) -> list[str]:
        raw = self._task.args.get("id")
        if isinstance(raw, str) and raw.strip():
            return [raw.strip()]
        if isinstance(raw, list) and raw:
            return [str(item).strip() for item in raw if str(item).strip()]
        raise AnsibleActionFail(
            "package_install requires 'id' as a package id or a list of ids."
        )

    def _spec_for(
        self,
        registry,
        package_id: str,
        distribution: str,
        os_family: str,
        role: str | None,
    ):
        declaration = registry.get(package_id)
        if declaration is None:
            raise AnsibleActionFail(
                f"Package id '{package_id}' is declared in no meta/packages.yml. "
                f"Declare it in the owning role before installing it."
            )
        if role and not declaration.shared and declaration.role != role:
            raise AnsibleActionFail(
                f"Role '{role}' installs '{package_id}', which "
                f"'{declaration.role}' declares. A role may only install ids "
                f"from its own {ROLE_FILE_META_PACKAGES} or from the shared "
                f"root {ROLE_FILE_META_PACKAGES}. Move the package to the root "
                f"file when more than one role needs it."
            )
        try:
            spec = resolve(declaration, distribution, os_family)
        except PackagesShapeError as exc:
            raise AnsibleActionFail(str(exc)) from exc
        if spec is None:
            raise AnsibleActionFail(
                f"Package '{package_id}' has no mapping for distribution "
                f"'{distribution}' (os_family '{os_family}') in {declaration.path}."
            )
        return spec
