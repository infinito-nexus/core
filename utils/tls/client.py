from __future__ import annotations

import functools
import http.client
import socket
import ssl
from urllib.parse import SplitResult, urlsplit

from utils.networks.reachability import network, network_of


def checked_origin(url: str) -> SplitResult:
    """
    Args:
        url: the address a client is about to send a credential to.

    Returns:
        Its parts: an ``https://`` URL, or an ``http://`` URL whose host
        belongs to a network that terminates no TLS, so plain http is the
        only origin it has.

    Raises:
        ValueError: any other URL, or one without a host.
    """
    parts = urlsplit(url)
    host = parts.hostname
    if host and parts.scheme == "https":
        return parts
    if host and parts.scheme == "http" and not network(network_of(host)).tls:
        return parts
    raise ValueError(
        f"{parts.scheme}://{host or ''} is no https:// URL and no http:// URL "
        "of a network without TLS"
    )


class _ProxiedHTTPConnection(http.client.HTTPConnection):
    def __init__(self, proxy: str, origin: str, timeout: float) -> None:
        """
        Args:
            proxy: ``<name>:<port>`` of the egress proxy.
            origin: ``http://<host>[:<port>]`` every request path is prefixed
                with, so the proxy receives an absolute-form request.
            timeout: the socket timeout in seconds.
        """
        name, _, port = proxy.rpartition(":")
        super().__init__(name, int(port), timeout=timeout)
        self._origin = origin

    def putrequest(self, method: str, url: str, *args, **kwargs) -> None:
        super().putrequest(method, self._origin + (url or "/"), *args, **kwargs)


def http_connection(
    host: str, port: int | None, timeout: float, proxy: str | None = None
) -> http.client.HTTPConnection:
    """
    Args:
        host: the plain-http server, an origin ``checked_origin`` let through.
        port: its port, None for the http default.
        timeout: the socket timeout in seconds.
        proxy: ``<name>:<port>`` of an egress proxy (``EGRESS_PROXY``); None
            connects to the server directly.

    Returns:
        A connection to the server, or to the proxy that forwards each
        request as an absolute-form ``http://`` request without a tunnel.
    """
    if not proxy:
        return http.client.HTTPConnection(host, port, timeout=timeout)
    netloc = f"{host}:{port}" if port else host
    return _ProxiedHTTPConnection(proxy, f"http://{netloc}", timeout)


def tls_context(cafile: str | None) -> ssl.SSLContext:
    """
    Args:
        cafile: the deployment CA under ``TLS_MODE`` ``self_signed``, trusted
            beside the system store; None trusts the system store alone.
    """
    context = ssl.create_default_context()
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    if cafile:
        context.load_verify_locations(cafile=cafile)
    return context


def https_connection(
    host: str,
    port: int,
    context: ssl.SSLContext,
    timeout: float,
    proxy: str | None = None,
) -> http.client.HTTPSConnection:
    """
    Args:
        host: the HTTPS server.
        port: its port.
        context: see ``tls_context``.
        timeout: the socket timeout in seconds.
        proxy: ``<name>:<port>`` of an egress proxy (``EGRESS_PROXY``); None
            connects to the server directly.

    Returns:
        A connection to the server, through a ``CONNECT`` tunnel of the proxy
        when one is given, whose certificate is checked against ``host``.
    """
    if not proxy:
        return http.client.HTTPSConnection(host, port, context=context, timeout=timeout)
    name, _, proxy_port = proxy.rpartition(":")
    connection = http.client.HTTPSConnection(
        name, int(proxy_port), context=context, timeout=timeout
    )
    connection.set_tunnel(host, port)
    return connection


TUNNEL_ANSWER_LIMIT = 16384


def egress_tunnel(proxy: str, address: str, target, timeout, source_address=None):
    """
    Args:
        proxy: ``<name>:<port>`` of the egress proxy (``EGRESS_PROXY``).
        address: the pinned address the tunnel ends at, never a name.
        target: ``(host, port)`` the connection asked for; only its port counts.
        timeout: the socket timeout in seconds.
        source_address: the local address to bind, or None.

    Returns:
        A socket the proxy has opened a ``CONNECT`` tunnel to ``address`` on.

    Raises:
        OSError: the proxy closed or refused the tunnel; the message names it.
    """
    name, _, proxy_port = proxy.rpartition(":")
    tunnel = socket.create_connection((name, int(proxy_port)), timeout, source_address)
    pinned = f"[{address}]:{target[1]}" if ":" in address else f"{address}:{target[1]}"
    try:
        _open_tunnel(tunnel, proxy, pinned)
    except BaseException:
        tunnel.close()
        raise
    return tunnel


def _open_tunnel(tunnel: socket.socket, proxy: str, pinned: str) -> None:
    """
    Args:
        tunnel: the socket connected to the egress proxy.
        proxy: ``<name>:<port>`` of the egress proxy, as the errors name it.
        pinned: ``<address>:<port>`` the ``CONNECT`` asks for.

    Raises:
        OSError: the proxy closed or refused the tunnel.
    """
    tunnel.sendall(f"CONNECT {pinned} HTTP/1.1\r\nHost: {pinned}\r\n\r\n".encode())
    answer = b""
    while b"\r\n\r\n" not in answer:
        chunk = tunnel.recv(1)
        if not chunk or len(answer) > TUNNEL_ANSWER_LIMIT:
            raise OSError(f"the egress proxy {proxy} closed the tunnel to {pinned}")
        answer += chunk
    status = answer.split(b"\r\n", 1)[0].decode(errors="replace")
    if status.split(" ")[1:2] != ["200"]:
        raise OSError(f"the egress proxy {proxy} refused {pinned}: {status}")


class _PinnedHTTPConnection(http.client.HTTPConnection):
    def __init__(self, netloc: str, tunnel, **options) -> None:
        """
        Args:
            netloc: ``<name>[:<port>]`` the ``Host`` header names.
            tunnel: opens the socket in place of resolving ``<name>``.
            **options: the keyword arguments of the parent connection.
        """
        super().__init__(netloc, **options)
        self._create_connection = tunnel


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, netloc: str, tunnel, **options) -> None:
        """
        Args:
            netloc: ``<name>[:<port>]`` the ``Host`` header, SNI and the
                certificate check name.
            tunnel: opens the socket in place of resolving ``<name>``.
            **options: the keyword arguments of the parent connection.
        """
        super().__init__(netloc, **options)
        self._create_connection = tunnel


def pinned_connection(
    origin: str,
    address: str,
    proxy: str,
    context: ssl.SSLContext,
    timeout: float,
) -> http.client.HTTPConnection:
    """
    Args:
        origin: the origin ``checked_origin`` accepts, ``<scheme>://<name>[:<port>]``.
        address: the pinned address of the server that serves ``<name>``.
        proxy: ``<name>:<port>`` of the egress proxy (``EGRESS_PROXY``).
        context: see ``tls_context``; unused for an http origin.
        timeout: the socket timeout in seconds.

    Returns:
        A connection whose socket is a ``CONNECT`` tunnel of the proxy to
        ``address`` at the origin's port, so ``<name>`` is never resolved,
        while the ``Host`` header and, for https, SNI and the certificate
        check name ``<name>``.
    """
    parts = checked_origin(origin)
    tunnel = functools.partial(egress_tunnel, proxy, address)
    if parts.scheme == "https":
        return _PinnedHTTPSConnection(
            parts.netloc, tunnel, context=context, timeout=timeout
        )
    return _PinnedHTTPConnection(parts.netloc, tunnel, timeout=timeout)
