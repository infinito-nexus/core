#!/bin/sh
printf "%s\n" "$*" >> "$FAKE_LOG"; [ "$1" = "validate-answer" ] && cp "$2" "$FAKE_ANSWER"; [ "$1" = prepare-iso ] && : > "$FAKE_DIR/prepared"; exit 0
