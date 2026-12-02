# Mixxx

## Description

[Mixxx](https://mixxx.org/) is a free and open source DJ application with decks, beat and key detection, tempo sync, effects, controller mappings and a built-in Auto DJ.

## Overview

This role installs Mixxx on a workstation through the system package manager, or from Flathub where the distribution ships no package.
It writes no library path, sound hardware or controller mapping. Mixxx asks for those on its first start, because they depend on the audio interface and the controller plugged into the machine.

Mixxx is the live half of the DJ setup. The role `dsk-clubcraft` is the half an agent drives through the Model Context Protocol, and both read the same music folder.

## Features

- **Live mixing:** Decks with sync, key lock, loops, hot cues and effects.
- **Auto DJ:** Mixxx crossfades through a playlist on its own, which gives a first continuous set without any DJ skill.
- **Library analysis:** Tempo, beat grid and musical key are detected on import.
- **Distribution packages:** Arch, Debian, Ubuntu and Fedora install their own `mixxx` package, CentOS Stream installs `org.mixxx.Mixxx` from Flathub.

## Further Resources

- [Mixxx](https://mixxx.org/)
- [Mixxx manual on Auto DJ](https://manual.mixxx.org/2.5/en/chapters/djing_with_mixxx)
