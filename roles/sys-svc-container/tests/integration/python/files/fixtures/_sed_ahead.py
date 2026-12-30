#!/usr/bin/env python3
import sys

held = sys.stdin.buffer.readline()
for line in iter(sys.stdin.buffer.readline, b""):
    if held == b".\n":
        break
    sys.stdout.buffer.write(held)
    held = line
