#!/bin/sh
exec s6-setuidgid prosody "${0%/*}/server"
