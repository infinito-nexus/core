#!/bin/sh
link="${APP_BASE_DIR}/public/storage"
if [ ! -L "${link}" ]; then
  ln -s "${APP_BASE_DIR}/storage/app/public" "${link}"
fi
