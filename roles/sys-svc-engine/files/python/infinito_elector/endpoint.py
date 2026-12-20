"""How clients find the writer once an instance has been promoted."""

from __future__ import annotations

import abc


class Endpoint(abc.ABC):
    """Routing that has to be told who the writer is.

    An endpoint that asks for itself, such as a proxy polling ``GET /writer``,
    needs none of this.
    """

    @abc.abstractmethod
    def announce(self) -> None:
        """Send clients to this instance and to no other. Repeatable.

        Raises:
            LockError: the routing could not be changed.
        """

    @abc.abstractmethod
    def withdraw(self) -> None:
        """Stop sending clients to this instance.

        Raises:
            LockError: the routing could not be changed.
        """
