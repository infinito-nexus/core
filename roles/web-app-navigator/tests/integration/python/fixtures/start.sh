#!/bin/sh
set -eu
cd "${IMAGE}/app/static/css"
echo ":root {}" >color.css
cat custom.css color.css
