#!/bin/sh
# Param: PATH... - the files that the program of the image writes when it starts
set -eu
for path; do
	: >"${IMAGE}${path}"
done
echo "started"
