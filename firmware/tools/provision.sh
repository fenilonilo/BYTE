#!/usr/bin/env bash
# Builds out/nvs.bin: Wi-Fi, server address, Caddy's root certificate and a fresh device
# session (Spec 8). Run on the server, from firmware/. The master token is typed once and
# goes only to POST /auth/login; it is never written to disk or to the device.
set -euo pipefail
cd "$(dirname "$0")/.."
IDF_IMAGE=${IDF_IMAGE:-espressif/idf:v5.4.1}

read -rp "Server LAN address [192.168.0.44]: " HOST
HOST=${HOST:-192.168.0.44}
read -rp "Wi-Fi network (2.4 GHz): " SSID
read -rsp "Wi-Fi password: " PASS; echo
read -rsp "BYTE_API_TOKEN (master token, not stored): " MASTER; echo

mkdir -p out && chmod 700 out
umask 077

# Caddy's local root: the device trusts only this certificate.
(cd .. && docker compose exec -T caddy cat /data/caddy/pki/authorities/local/root.crt) > out/ca.pem
grep -q "BEGIN CERTIFICATE" out/ca.pem || { echo "could not read Caddy's root certificate" >&2; exit 1; }

# The name the device checks on the server's certificate: its first DNS or IP SAN.
CN=$(echo | timeout 5 openssl s_client -connect "$HOST:443" 2>/dev/null \
    | openssl x509 -noout -ext subjectAltName 2>/dev/null \
    | grep -oE '(DNS:|IP Address:)[^,]+' | head -1 | sed -E 's/^(DNS:|IP Address:)//')
[ -n "$CN" ] || { echo "could not read the server certificate at $HOST:443" >&2; exit 1; }
echo "certificate name: $CN"

# Sign the device in. The token travels in a header read from stdin, never on the command line.
CURL_HOST=$HOST
[[ $CN =~ ^[0-9.]+$ ]] || CURL_HOST=$CN
RESP=$(printf 'Authorization: Bearer %s\n' "$MASTER" \
    | curl -fsS --cacert out/ca.pem --resolve "$CURL_HOST:443:$HOST" -X POST -H @- \
        "https://$CURL_HOST/api/v1/auth/login")
unset MASTER
REFRESH=$(printf '%s' "$RESP" | python3 -c 'import json,sys; print(json.load(sys.stdin)["refresh_token"])')

# NVS keys must match main/config.c.
SSID="$SSID" PASS="$PASS" HOST="$HOST" CN="$CN" REFRESH="$REFRESH" python3 - <<'EOF'
import csv, os
with open("out/nvs.csv", "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["key", "type", "encoding", "value"])
    w.writerow(["byte", "namespace", "", ""])
    for key, env in [("ssid", "SSID"), ("pass", "PASS"), ("host", "HOST"), ("cn", "CN"), ("refresh", "REFRESH")]:
        w.writerow([key, "data", "string", os.environ[env]])
    w.writerow(["ca", "file", "string", "/project/out/ca.pem"])
EOF

docker run --rm -u "$(id -u):$(id -g)" -e HOME=/tmp -v "$PWD:/project" -w /project "$IDF_IMAGE" \
    bash -c 'python $IDF_PATH/components/nvs_flash/nvs_partition_generator/nvs_partition_gen.py \
        generate out/nvs.csv out/nvs.bin 0x6000' >/dev/null
rm -f out/nvs.csv
echo "ok: out/nvs.bin (flash it at 0x9000; see README). It holds secrets: never commit or share it."
