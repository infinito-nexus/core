#!/bin/sh
# Param: $STUB_DIR   holds the stored `object` and the logs `argv`, `config` and `methods`
# Param: $STUB_FAIL  method the storage refuses with an HTTP error
refuse() {
	if grep -qx fail "$STUB_DIR/config"; then exit 22; fi
	echo "<Error/>"
	exit 0
}
printf '%s\n' "$*" >>"$STUB_DIR/argv"
cat >"$STUB_DIR/config"
method=GET
body=
while [ $# -gt 0 ]; do
	case "$1" in
	--head) method=HEAD ;;
	-X)
		method=$2
		shift
		;;
	--data-binary)
		body=${2#@}
		shift
		;;
	-*) shift ;;
	esac
	shift
done
echo "$method" >>"$STUB_DIR/methods"
[ "$method" != "$STUB_FAIL" ] || refuse
case "$method" in
PUT) exec cp "$body" "$STUB_DIR/object" ;;
DELETE) exec rm "$STUB_DIR/object" ;;
esac
[ -f "$STUB_DIR/object" ] || refuse
[ "$method" = HEAD ] || cat "$STUB_DIR/object"
