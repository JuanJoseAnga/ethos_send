#!/bin/sh
set -eu

NEXUS_BROWSER_API_URL="${NEXUS_BROWSER_API_URL:-/api}"
UI_REQUEST_TIMEOUT_SECONDS="${UI_REQUEST_TIMEOUT_SECONDS:-120}"
export NEXUS_BROWSER_API_URL UI_REQUEST_TIMEOUT_SECONDS

envsubst \
  '$NEXUS_BROWSER_API_URL $UI_REQUEST_TIMEOUT_SECONDS' \
  < /opt/agent-ui/config.template.json \
  > /usr/share/nginx/html/assets/config.json
