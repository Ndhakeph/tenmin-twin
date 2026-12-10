#!/usr/bin/env bash
# Send an order to the Cyberwave workflow "TenMin: order to tote" over HTTP (what any order system would do).
#   ./order.sh DEMO-1 MILK,CHIPS
set -euo pipefail
cd "$(dirname "$0")"
KEY=$(grep -E '^CYBERWAVE_API_KEY=' .env | cut -d= -f2- | tr -d '"'"'"' ')
WORKFLOW=acdcfa79-fcc1-4105-a93f-0f0155207fc5
curl -sS -X POST "https://api.cyberwave.com/api/v1/workflows/$WORKFLOW/trigger" \
  -H "Authorization: Bearer $KEY" -H "Content-Type: application/json" \
  -d "{\"params\": {\"order_id\": \"${1:?order id}\", \"items\": \"${2:?items e.g. MILK,CHIPS}\"}}"
echo
