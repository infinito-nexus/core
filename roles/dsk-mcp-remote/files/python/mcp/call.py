#!/usr/bin/env python3
"""Call the tools of a remote MCP server over streamable HTTP.

Inputs:
    server: path of a private JSON file holding the server's url and bearer.
    list: print the server's tools with their input schemas.
    call TOOL [ARGUMENTS]: call TOOL with a JSON object of arguments.
Outputs:
    The JSON-RPC result as JSON on stdout. Exit status 1 on a transport or
    protocol error, and on a tool result flagged isError.
"""

import argparse
import json
import sys
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

PROTOCOL_VERSION = "2025-06-18"
TIMEOUT_SECONDS = 300
CLIENT = {"name": "infinito-mcp-call", "version": "1.0.0"}


class McpError(Exception):
    pass


def messages(body, content_type):
    """Decode the JSON-RPC messages of one HTTP response body.

    Args:
        body: response text.
        content_type: value of the Content-Type response header.

    Returns:
        List of decoded messages; a text/event-stream body yields one per event.
    """
    if not content_type.startswith("text/event-stream"):
        return [json.loads(body)] if body.strip() else []
    decoded = []
    for event in body.replace("\r\n", "\n").split("\n\n"):
        data = "\n".join(
            line[5:].removeprefix(" ")
            for line in event.split("\n")
            if line.startswith("data:")
        )
        if data:
            decoded.append(json.loads(data))
    return decoded


class Session:
    """One MCP session against a streamable HTTP endpoint.

    Args:
        url: the server's MCP endpoint.
        bearer: token sent as ``Authorization: Bearer``.
        opener: ``urllib.request.urlopen`` compatible callable.
    """

    def __init__(self, url, bearer, opener):
        self.url = url
        self.bearer = bearer
        self.opener = opener
        self.session_id = None
        self.protocol = None
        self.last_id = 0

    def post(self, message):
        headers = {
            "Authorization": f"Bearer {self.bearer}",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self.session_id:
            headers["Mcp-Session-Id"] = self.session_id
        if self.protocol:
            headers["MCP-Protocol-Version"] = self.protocol
        request = urllib.request.Request(  # noqa: S310 - execute() admits only an http(s) URL
            self.url,
            data=json.dumps(message).encode(),
            headers=headers,
            method="POST",
        )
        with self.opener(request, timeout=TIMEOUT_SECONDS) as response:
            return response.headers, response.read().decode()

    def request(self, method, params):
        self.last_id += 1
        headers, body = self.post(
            {"jsonrpc": "2.0", "id": self.last_id, "method": method, "params": params}
        )
        self.session_id = headers.get("Mcp-Session-Id") or self.session_id
        for message in messages(body, headers.get("Content-Type", "")):
            if message.get("id") != self.last_id:
                continue
            if "error" in message:
                raise McpError(
                    f"{method}: {message['error'].get('message', 'server error')}"
                )
            return message["result"]
        raise McpError(f"{method}: the server sent no response")

    def initialize(self):
        result = self.request(
            "initialize",
            {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": CLIENT,
            },
        )
        self.protocol = result.get("protocolVersion", PROTOCOL_VERSION)
        self.post({"jsonrpc": "2.0", "method": "notifications/initialized"})


def list_tools(session):
    tools = []
    params = {}
    while True:
        result = session.request("tools/list", params)
        tools.extend(result.get("tools", []))
        if not result.get("nextCursor"):
            return {"tools": tools}
        params = {"cursor": result["nextCursor"]}


def call_tool(session, tool, arguments):
    return session.request("tools/call", {"name": tool, "arguments": arguments})


def execute(args, opener):
    """Run one command against the server the credential file names.

    Args:
        args: parsed command line.
        opener: ``urllib.request.urlopen`` compatible callable.

    Returns:
        The JSON-RPC result of the command.
    """
    server = json.loads(Path(args.server).read_text())
    if urlsplit(server["url"]).scheme not in ("http", "https"):
        raise ValueError("the server URL must use http or https")
    session = Session(server["url"], server["bearer"], opener)
    session.initialize()
    if args.command == "list":
        return list_tools(session)
    arguments = json.loads(args.arguments)
    if not isinstance(arguments, dict):
        raise TypeError("tool arguments must be a JSON object")
    return call_tool(session, args.tool, arguments)


def main(argv=None, opener=urllib.request.urlopen):
    parser = argparse.ArgumentParser(prog="infinito-mcp-call")
    parser.add_argument("server")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list")
    call = commands.add_parser("call")
    call.add_argument("tool")
    call.add_argument("arguments", nargs="?", default="{}")
    args = parser.parse_args(argv)
    try:
        result = execute(args, opener)
    except (McpError, OSError, ValueError, TypeError, KeyError) as error:
        print(f"infinito-mcp-call: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 1 if result.get("isError") else 0


if __name__ == "__main__":
    sys.exit(main())
