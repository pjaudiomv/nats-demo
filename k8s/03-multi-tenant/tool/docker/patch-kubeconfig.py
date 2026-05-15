"""Rewrite host-loopback API server URLs in the mounted kubeconfig.

When natsync runs inside a Docker container against a Docker Desktop host,
kubeconfigs from k3d/kind point the API server at 0.0.0.0 or 127.0.0.1 —
both of which inside the container are the container's own loopback, not
the host's. This script writes a patched copy of the kubeconfig with those
URLs rewritten to `host.docker.internal` and forces `insecure-skip-tls-verify`
on each affected cluster so the cert SAN mismatch doesn't bite.

Skip the patch by setting `NATSYNC_PATCH_KUBECONFIG=0` (or empty) — needed
on Linux when running with `--network host`, where the original 0.0.0.0
already works and `host.docker.internal` doesn't exist.

Prints the path to the patched kubeconfig on stdout, which the entrypoint
shell uses as `KUBECONFIG`. If no patch was needed (no loopback URLs in
the kubeconfig, or env opt-out), prints nothing and exits 0.
"""

import os
import sys
from pathlib import Path

import yaml


def main() -> int:
    flag = os.environ.get("NATSYNC_PATCH_KUBECONFIG", "1").strip().lower()
    if flag in ("", "0", "false", "no", "off"):
        return 0

    src_path = os.environ.get("KUBECONFIG") or str(Path.home() / ".kube" / "config")
    src = Path(src_path)
    if not src.exists():
        return 0

    try:
        with src.open() as f:
            cfg = yaml.safe_load(f) or {}
    except Exception as e:
        print(f"natsync: failed to read {src}: {e}", file=sys.stderr)
        return 0

    changed = False
    for entry in cfg.get("clusters") or []:
        cluster = entry.get("cluster") or {}
        server = cluster.get("server", "")
        new = server.replace("//0.0.0.0:", "//host.docker.internal:") \
                    .replace("//127.0.0.1:", "//host.docker.internal:") \
                    .replace("//localhost:", "//host.docker.internal:")
        if new == server:
            continue
        cluster["server"] = new
        cluster["insecure-skip-tls-verify"] = True
        cluster.pop("certificate-authority-data", None)
        cluster.pop("certificate-authority", None)
        entry["cluster"] = cluster
        changed = True

    if not changed:
        return 0

    dst = Path("/tmp/kubeconfig-natsync")
    with dst.open("w") as f:
        yaml.safe_dump(cfg, f)

    print(dst)
    return 0


if __name__ == "__main__":
    sys.exit(main())
