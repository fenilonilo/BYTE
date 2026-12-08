#!/usr/bin/env bash
# Signs the phone in ahead of time: trades BYTE_API_TOKEN (read from ../../.env, never printed)
# for a device refresh token and writes byte.secrets.properties (gitignored, 0600), which the
# build bakes into the APK. The app seals it in the Android Keystore on first launch.
# Run on the server, before ./gradlew assembleRelease.
set -euo pipefail
cd "$(dirname "$0")"
SERVER="${BYTE_APP_SERVER:-https://server.tail000a86.ts.net}"
API="${BYTE_LOCAL_API:-http://127.0.0.1:8000}"
master="$(grep -E '^BYTE_API_TOKEN=' ../../.env | head -1 | cut -d= -f2- | tr -d '"'"'"' \r')"
[ -n "$master" ] || { echo "BYTE_API_TOKEN not found in ../../.env" >&2; exit 1; }
refresh="$(curl -sS -m 10 -X POST -H "Authorization: Bearer $master" "$API/api/v1/auth/login" \
  | python3 -c 'import sys,json; print(json.load(sys.stdin)["refresh_token"])')"
umask 077
printf 'server=%s\nseed_refresh=%s\n' "$SERVER" "$refresh" > byte.secrets.properties
echo "byte.secrets.properties written for $SERVER"
