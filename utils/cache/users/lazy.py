"""The users of one scope, each rendered on its first read."""

from __future__ import annotations

import contextlib
import copy
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from utils.cache.base import _RENDER_GUARD, _render_with_templar
from utils.cache.users.email_policy import drop_mail_domain_secondaries

if TYPE_CHECKING:
    from collections.abc import Iterator


class LazyUsers(Mapping[str, Any]):
    """The users of one call, each rendered with the variables of that call."""

    def __init__(
        self,
        unrendered: dict[str, Any],
        *,
        nested: dict[str, Any],
        variables: Mapping[str, Any],
        templar: Any,
    ) -> None:
        """
        Args:
            unrendered: every user, placeholders filled, templates unrendered.
            nested: what a users lookup inside a render of this payload reads.
            variables: the variables scope of the creating call.
            templar: the templar to render with; ``None`` renders nothing.
        """
        self.nested = nested
        self.rendering = False
        self._unrendered = unrendered
        self._variables = dict(variables)
        self._templar = templar
        available = getattr(templar, "available_variables", None)
        self._available = dict(available) if available else available
        self._rendered: dict[str, Any] = {}
        self._full: dict[str, Any] | None = None

    @contextlib.contextmanager
    def _scope(self) -> Iterator[None]:
        outer = getattr(_RENDER_GUARD, "users", False), self.rendering
        swap = hasattr(self._templar, "available_variables")
        if swap:
            current = self._templar.available_variables
            self._templar.available_variables = self._available
        _RENDER_GUARD.users = self.rendering = True
        try:
            yield
        finally:
            _RENDER_GUARD.users, self.rendering = outer
            if swap:
                self._templar.available_variables = current

    def _render(self, user_keys: list[str]) -> None:
        pending = {
            key: self._unrendered[key] for key in user_keys if key not in self._rendered
        }
        if not pending:
            return
        with self._scope():
            rendered = _render_with_templar(
                pending,
                templar=self._templar,
                variables=self._variables,
                raw_users=self._unrendered,
            )
        self._rendered.update(drop_mail_domain_secondaries(rendered))

    def materialize(self) -> dict[str, Any]:
        """
        Returns:
            Every user rendered; the same dict on every call.
        """
        if self._full is None:
            self._render(list(self._unrendered))
            self._full = {key: self._rendered[key] for key in self._unrendered}
        return self._full

    def __getitem__(self, user_key: str) -> Any:
        if user_key not in self._unrendered:
            raise KeyError(user_key)
        self._render([user_key])
        return self._rendered[user_key]

    def __contains__(self, user_key: object) -> bool:
        return user_key in self._unrendered

    def get(self, user_key: str, default: Any = None) -> Any:
        """
        Args:
            user_key: the canonical key of the user to read.
            default: the answer for a key the payload does not know.

        Returns:
            The rendered user or the default. A ``KeyError`` of the render is
            raised, where ``Mapping.get`` would answer the default.
        """
        if user_key not in self:
            return default
        return self[user_key]

    def __iter__(self) -> Iterator[str]:
        return iter(self._unrendered)

    def __len__(self) -> int:
        return len(self._unrendered)

    def __repr__(self) -> str:
        return repr(self.materialize())

    def __deepcopy__(self, memo: dict[int, Any]) -> dict[str, Any]:
        return copy.deepcopy(self.materialize(), memo)

    def __reduce__(self) -> tuple:
        return (dict, (self.materialize(),))
