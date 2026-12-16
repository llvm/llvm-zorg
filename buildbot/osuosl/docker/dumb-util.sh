#!/usr/bin/env bash

# Exit immediately if a command exits with a non-zero status
set -euo pipefail

: "${BUILDERNAME:=dumb-builder}"
: "${BUILDBOT_BASEDIR:=$HOME/worker}"
: "${DUMB_TEMPLATES:=$BUILDBOT_BASEDIR/templates}"
: "${DUMB_PROXY_INI:=$DUMB_TEMPLATES/$BUILDERNAME.ini}"
SCRIPT_NAME=$(basename $0)
export DUMB_PROXY_INI

exec "$DUMB_WORKER_DIR/bin/dumb-proxy.py" "$SCRIPT_NAME" "$@"
