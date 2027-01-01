from __future__ import annotations

import threading
import time

from engine import LABEL_OWNER, LABEL_PLATFORM, AgentGoneError, EngineError

from agents import Agents, agent_name, pick, render_config

CALLER_PAUSE_SECONDS = 1


class PodAgents(Agents):
    """
    Args:
        settings: those of ``Agents``, with a :class:`pods.PodBackend` as
            ``backend``. A pod has no name its neighbours resolve and no key in
            its environment: the broker calls it by its address, and hands key
            and config over on its call.
    """

    def __init__(self, **settings):
        super().__init__(**settings)
        self._callers = {}
        self._callers_guard = threading.Lock()
        self._unstopped = set()

    def _spec(self, platform, owner, key, instance=None):
        spec = self.platforms[platform]
        return {
            "name": agent_name(instance or platform, owner),
            "image": spec["image"],
            "entrypoint": spec["entrypoint"],
            "command": spec["command"],
            "env": spec["env"],
            "key_env": spec["key_env"],
            "config_path": spec["config_path"],
            "labels": {LABEL_PLATFORM: platform, LABEL_OWNER: owner},
            "data": spec["data"],
            "writable": spec["writable"],
            "storage": spec["storage"],
            "user": spec["user"],
            "nano_cpus": int(float(spec["cpus"]) * 1_000_000_000),
            "memory": int(spec["mem_limit"]),
            "memory_reservation": int(spec["mem_reservation"]),
        }

    def _key_of(self, detail):
        return self.backend.key_of(detail)

    def _host_of(self, name):
        return self.backend.host_of(name)

    def ensure(self, platform, owner, instance=None):
        """Return ``(address, key)`` of the agent, as ``Agents.ensure`` does.

        Args:
            platform: a key of ``platforms``.
            owner: Open WebUI user id of the caller.
            instance: the agent name part from ``resolve``; the platform when None.
        """
        self._unstopped.discard(agent_name(instance or platform, owner))
        try:
            return super().ensure(platform, owner, instance)
        except AgentGoneError as error:
            self.log("agent_gone", platform=platform, owner=owner, error=str(error))
            return super().ensure(platform, owner, instance)

    def _forget(self, key):
        self._keys.pop(key, None)
        self._agent_models.pop(key, None)

    def _remember(self, detail):
        if detail["Name"] in self._unstopped:
            return None
        return super()._remember(detail)

    def _stop(self, detail):
        try:
            self.backend.delete(detail)
        finally:
            self._forget(self._key_of(detail))
        self.backend.await_end(detail)

    def stop_owner(self, platform, owner):
        """Stop the agent of a user who may not have it any more.

        Args:
            platform: the agent name part from ``resolve``.
            owner: Open WebUI user id of the caller.
        """
        name = agent_name(platform, owner)
        self._unstopped.add(name)
        for key, (holder, runtime) in tuple(self._keys.items()):
            if holder == owner and platform.startswith(runtime):
                self._forget(key)
        try:
            super().stop_owner(platform, owner)
        except (EngineError, OSError) as error:
            self.log("stop_failed", platform=platform, owner=owner, error=str(error))
        else:
            self._unstopped.discard(name)

    def _repeat_stops(self):
        for name in tuple(self._unstopped):
            with self._lock_for(name):
                if name not in self._unstopped:
                    continue
                try:
                    if detail := self.backend.find(name):
                        self.backend.delete(detail)
                except (EngineError, OSError) as error:
                    self.log("stop_failed", agent=name, error=str(error))
                else:
                    self._unstopped.discard(name)
                    self._slot_freed()

    def _idle_seconds_of(self, name, detail):
        """Return how long an agent has been idle.

        Args:
            name: the agent.
            detail: what the backend says about it.
        """
        self._last_used.setdefault(name, time.monotonic())
        return super()._idle_seconds_of(name, detail)

    def _calls_too_often(self, address):
        with self._callers_guard:
            now = time.monotonic()
            self._callers = {
                caller: called
                for caller, called in self._callers.items()
                if now - called < CALLER_PAUSE_SECONDS
            }
            if address in self._callers:
                return True
            self._callers[address] = now
            return False

    def handover(self, name, address):
        """Return the key and the config of a starting agent, one line each, or None for any other caller.

        Args:
            name: the agent the caller says it is.
            address: where the call came from.
        """
        if self._calls_too_often(address):
            return None
        detail = self.backend.at(name, address)
        if detail is None:
            return None
        platform = pick(
            self.backend.labels_of(detail)[LABEL_PLATFORM], list(self.platforms)
        )
        if platform is None:
            return None
        key = self._remember(detail)
        if key is None:
            return None
        config = render_config(
            self.platforms[platform], self.model, self.relay_url, key, self.context
        )
        return f"{key}\n{config}\n"

    def _forget_the_gone(self):
        known = set(self._keys) | set(self._agent_models)
        live = {self._key_of(detail) for detail in self.backend.list_agents()}
        for key in known - live:
            self._forget(key)

    def reap(self):
        self._repeat_stops()
        self.backend.sweep()
        self._forget_the_gone()
        super().reap()
