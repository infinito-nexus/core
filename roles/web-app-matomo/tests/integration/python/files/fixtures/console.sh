#!/bin/sh
# Param: $STUB_LOG   file every call is appended to, with the state of the plugin files
# Param: $STUB_FAIL  console command that ends with an error
config=config/config.ini.php
files=gone
[ ! -d "plugins/$2" ] || files=there
echo "$1${2:+ $2, files $files}" >>"$STUB_LOG"
[ "$1" != "$STUB_FAIL" ] || exit 1
case "$1" in
plugin:activate) exec sed -i "s/^\[Plugins\]$/&\nPlugins[] = \"$2\"/" "$config" ;;
plugin:deactivate) exec sed -i "/^Plugins\[\] = \"$2\"$/d" "$config" ;;
esac
