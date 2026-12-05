#!/bin/sh
# Points the panel at BYTE_SERVER (e.g. the Tailscale address) instead of config.js's default.
# A bad value keeps the default and warns: the panel must still start.
set -eu
[ -n "${BYTE_SERVER:-}" ] || exit 0
case "$BYTE_SERVER" in
  *[!A-Za-z0-9.:/_-]*|"") echo "BYTE_SERVER ignored: unexpected characters" >&2; exit 0 ;;
  https://*) ;;
  *) echo "BYTE_SERVER ignored: must start with https://" >&2; exit 0 ;;
esac
printf "export const SERVER = '%s';\n" "${BYTE_SERVER%/}" > /usr/share/nginx/html/config.js
echo "panel talks to $BYTE_SERVER"
