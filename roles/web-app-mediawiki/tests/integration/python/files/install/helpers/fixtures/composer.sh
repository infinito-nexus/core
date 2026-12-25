#!/bin/sh
# Param: $STUB_LOG   file every call is appended to
# Param: $STUB_FAIL  1 lets the install fail
stripped=unstripped
[ ! -f stripped ] || stripped=stripped
without=
for option in dev plugins; do
	case " $* " in
	*" --no-$option "*) without="$without no $option," ;;
	esac
done
echo "composer $1 in ${PWD##*/},$without $stripped, as $COMPOSER_ROOT_VERSION" >>"$STUB_LOG"
[ "$STUB_FAIL" != 1 ] || exit 1
mkdir -p vendor && : >vendor/autoload.php
