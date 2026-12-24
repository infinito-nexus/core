#!/bin/bash
# Param: $STUB_LOG           file every write is appended to
# Param: $STUB_DATA_VERSION  EspoCRM version that wrote the data
# Param: $STUB_CURRENCIES    file that holds the currency list of the site
case "$*" in
"config:get version") echo "$STUB_DATA_VERSION" ;;
"config:get currencyList --json") cat "$STUB_CURRENCIES" ;;
"config:get defaultCurrency") echo EUR ;;
"config:get baseCurrency") echo USD ;;
"config:set currencyList "*)
	echo "command $*" >>"$STUB_LOG"
	echo "$3" >"$STUB_CURRENCIES"
	;;
*) exit 2 ;;
esac
