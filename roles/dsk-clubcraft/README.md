# ClubCraft

## Description

[ClubCraft](https://github.com/beneaze/ClubCraft) is an open source DJ studio and live performance application with automatic cues, harmonic mix planning, beat-matched transitions, stem separation and a built-in Model Context Protocol server.

## Overview

This role installs the pinned upstream Linux build under `/opt/clubcraft`, puts it on `PATH` as `clubcraft` and adds it to the application menu. Upstream publishes no digest for its release tarballs, so the role pins a sha256 taken from the released build itself and the download is verified against it. A rebuilt or replaced asset fails the deploy instead of being installed.

The pinned build is the linux-x64 tarball, and the role refuses a host of another architecture rather than linking a binary that cannot run there.

The same binary serves the Model Context Protocol over stdio when it is started as `clubcraft mcp`. It runs headless on the library the application uses, so a set an agent builds appears in an open ClubCraft window. Registration follows the host: the role declares `claude`, `codex` and `code` as services gated on whether `dsk-gnt-claude`, `dsk-gnt-codex` and `dsk-code` are deployed, and registers the server only with the clients that are present. Each registration first asks the client for its server list, so a second run adds nothing.

The library, stems, exports and recordings live in `~/Music/ClubCraft` of the workstation user. The separation models are not part of the tarball. ClubCraft downloads them on request in its own settings, and upstream lists their licences, some of which restrict commercial use.

The role `dsk-mixxx` is the live half of the DJ setup for mixing by hand.

## Features

- **Agent-built sets:** An MCP client searches the library by tempo, key and energy, builds a mix, sets the transitions and exports it.
- **No DJ skill needed:** Cues, mix points and the harmonic order come from the analysis, and automix moves faders and equalizers at the planned points.
- **Follows the host:** The MCP server is registered with each agent the workstation actually deploys.
- **Pinned and verified:** The release version and its sha256 live in the role, and a mismatch aborts the deploy.
- **Architecture-guarded:** A host that is not amd64 aborts before the download.

## Further Resources

- [ClubCraft releases](https://github.com/beneaze/ClubCraft/releases)
- [Model Context Protocol](https://modelcontextprotocol.io)
