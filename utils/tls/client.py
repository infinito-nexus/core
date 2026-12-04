from __future__ import annotations

import http.client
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
