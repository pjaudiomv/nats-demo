#!/bin/sh
# natsync container entrypoint.
#
# 1. Optionally rewrites any mounted kubeconfig so that API server URLs
#    using host-loopback addresses (0.0.0.0, 127.0.0.1, localhost) get
#    swapped for `host.docker.internal`. Skips when
#    NATSYNC_PATCH_KUBECONFIG=0.
# 2. Execs natsync with whatever args the user passed.

set -e

if KC="$(python /home/natsync/docker/patch-kubeconfig.py 2>/dev/null)" && [ -n "${KC}" ]; then
  export KUBECONFIG="${KC}"
fi

exec python -m natsync.cli "$@"
