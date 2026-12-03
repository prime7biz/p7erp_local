#!/usr/bin/env bash
# Create/update Cloudflare A record: platform.prime7erp.com -> server IP (proxied).
#
# Required env (do not commit values):
#   CLOUDFLARE_API_TOKEN  — Zone.DNS Edit on prime7erp.com
# Optional:
#   CLOUDFLARE_ZONE_ID    — if unset, looks up zone for CLOUDFLARE_ZONE_NAME
#   CLOUDFLARE_ZONE_NAME  — default prime7erp.com
#   PLATFORM_A_IP         — default 188.245.156.127
#   PLATFORM_DNS_PROXIED  — default true
set -euo pipefail

TOKEN="${CLOUDFLARE_API_TOKEN:-}"
ZONE_ID="${CLOUDFLARE_ZONE_ID:-}"
ZONE_NAME="${CLOUDFLARE_ZONE_NAME:-prime7erp.com}"
RECORD_NAME="platform.${ZONE_NAME}"
IP="${PLATFORM_A_IP:-188.245.156.127}"
PROXIED="${PLATFORM_DNS_PROXIED:-true}"

if [[ -z "${TOKEN}" ]]; then
  echo "ERROR: set CLOUDFLARE_API_TOKEN (Zone.DNS Edit) before running." >&2
  exit 1
fi

auth=(-H "Authorization: Bearer ${TOKEN}" -H "Content-Type: application/json")

if [[ -z "${ZONE_ID}" ]]; then
  ZONE_ID="$(curl -fsS "${auth[@]}" \
    "https://api.cloudflare.com/client/v4/zones?name=${ZONE_NAME}" \
    | python3 -c 'import json,sys; d=json.load(sys.stdin); r=d.get("result") or []; print(r[0]["id"] if r else "")')"
  if [[ -z "${ZONE_ID}" ]]; then
    echo "ERROR: could not resolve zone id for ${ZONE_NAME}" >&2
    exit 1
  fi
fi

EXISTING="$(curl -fsS "${auth[@]}" \
  "https://api.cloudflare.com/client/v4/zones/${ZONE_ID}/dns_records?type=A&name=${RECORD_NAME}" \
  | python3 -c 'import json,sys; d=json.load(sys.stdin); r=d.get("result") or []; print(r[0]["id"] if r else "")')"

BODY="$(python3 - <<PY
import json
print(json.dumps({
  "type": "A",
  "name": "platform",
  "content": "${IP}",
  "ttl": 1,
  "proxied": ${PROXIED},
}))
PY
)"

if [[ -n "${EXISTING}" ]]; then
  curl -fsS -X PUT "${auth[@]}" \
    --data "${BODY}" \
    "https://api.cloudflare.com/client/v4/zones/${ZONE_ID}/dns_records/${EXISTING}" \
    | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d.get("success"), d; print("UPDATED", d["result"]["name"], "->", d["result"]["content"], "proxied=", d["result"]["proxied"])'
else
  curl -fsS -X POST "${auth[@]}" \
    --data "${BODY}" \
    "https://api.cloudflare.com/client/v4/zones/${ZONE_ID}/dns_records" \
    | python3 -c 'import json,sys; d=json.load(sys.stdin); assert d.get("success"), d; print("CREATED", d["result"]["name"], "->", d["result"]["content"], "proxied=", d["result"]["proxied"])'
fi
