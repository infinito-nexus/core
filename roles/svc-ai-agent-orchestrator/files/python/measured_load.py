"""The load of the last cron tick, and what ``/status`` says of it."""

from __future__ import annotations

from utils.orchestrator import probe


class MeasuredLoad:
    """Measures the host and the lane once per tick and keeps that reading.

    Args:
        container: the lane container; empty measures nothing.
        engine_socket: the socket-proxy socket; empty (a server without Docker)
            measures nothing.
        timeout: seconds each socket step of the engine call may stall.
        log: the server's event logger.
    """

    def __init__(self, container, engine_socket, timeout, log):
        self.container = container
        self.engine_socket = engine_socket
        self.timeout = timeout
        self.log = log
        self.pair = None

    def tick(self, stat):
        """Measure this tick's load.

        Args:
            stat: the ``/proc/stat`` text of the last tick, None on the first.

        Returns:
            What ``probe.lane_load`` returns.
        """
        measured = (stat, None, False)
        try:
            measured = probe.lane_load(
                stat,
                container=self.container,
                engine_socket=self.engine_socket,
                timeout=self.timeout,
                log=self.log,
            )
        finally:
            self.pair = measured[1]
        return measured

    def status(self):
        """Returns:
        The CPU of the host and the lane in percent of the host, or the reason
        why there is no reading; without one no figure is named.
        """
        if self.pair is not None:
            host, lane = self.pair
            return {"available": True, "host_cpu": host.cpu, "lane_cpu": lane.cpu}
        if not self.engine_socket:
            reason = "ENGINE_SOCKET is not set"
        elif not self.container:
            reason = "INFINITO_INFRA_RUNNER_CONTAINER is not set"
        else:
            reason = "no reading at the last tick"
        return {"available": False, "reason": reason}
