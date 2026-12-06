#!/bin/sh
# Start the CLI. If a config path is set but the file is not mounted, fall back
# to built-in defaults so `docker run` still opens the dashboard.
set -eu

if [ -n "${HOMELAB_CONFIG:-}" ] && [ ! -f "${HOMELAB_CONFIG}" ]; then
  echo "Config ${HOMELAB_CONFIG} not found; starting with built-in defaults." >&2
  unset HOMELAB_CONFIG
fi

exec homelab-copilot "$@"
