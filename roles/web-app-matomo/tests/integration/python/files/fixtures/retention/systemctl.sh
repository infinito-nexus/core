#!/bin/sh
if [ "$1" = show ]; then
	printf 'LoadState=loaded\nActiveState=inactive\nUnitFileState=static\n'
fi
