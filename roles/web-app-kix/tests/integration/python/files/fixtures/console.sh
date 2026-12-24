#!/bin/sh
# Param: $STUB_DIR          holds the log `calls` and the `imported` picture
# Param: $STUB_IMPORT_SAYS  answer to an import
# Param: $STUB_FAIL         console command that ends with an error
echo "$1" >>"$STUB_DIR/calls"
[ "$1" != "$STUB_FAIL" ] || exit 1
[ "$1" = Admin::ObjectIcon::Import ] || exit 0
picture=$(tail -n 1 "$3" | cut -d'"' -f8)
cp "$5/$picture" "$STUB_DIR/imported"
echo "$STUB_IMPORT_SAYS"
