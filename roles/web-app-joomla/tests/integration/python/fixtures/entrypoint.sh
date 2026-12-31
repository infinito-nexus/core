#!/bin/bash
set -euo pipefail
cd "$JOOMLA_WEBROOT"
[ ! -s configuration.php ] || exec "$@"
mkdir .joomla-initializing
tar --create --file - --directory "$IMAGE_SOURCE" --one-file-system . |
	tar --extract --file - --no-overwrite-dir --no-same-owner
echo '<?php' >configuration.php
rmdir .joomla-initializing
