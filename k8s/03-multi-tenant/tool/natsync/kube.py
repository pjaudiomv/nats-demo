"""kubectl wrapper for reading and writing labeled NATS-platform Secrets."""

import base64
import json
import shutil
import subprocess
from dataclasses import dataclass

import yaml

LABEL_MANAGED = "nats-platform.io/managed"
LABEL_TENANT = "nats-platform.io/tenant"
LABEL_USER = "nats-platform.io/user"


@dataclass(frozen=True)
class ManagedSecret:
    name: str
    namespace: str
    tenant: str
    user: str


class KubeError(RuntimeError):
    pass


class Kube:
    def __init__(self):
        if shutil.which("kubectl") is None:
            raise KubeError("kubectl is required on PATH")

    def _run(self, *args: str, stdin: str | None = None) -> str:
        proc = subprocess.run(
            ["kubectl", *args],
            capture_output=True,
            text=True,
            input=stdin,
        )
        if proc.returncode != 0:
            raise KubeError(
                f"kubectl {' '.join(args)} failed (exit {proc.returncode}):\n{proc.stderr}"
            )
        return proc.stdout

    # --- read ---------------------------------------------------------------

    def list_managed_secrets(self) -> list[ManagedSecret]:
        out = self._run(
            "get", "secret",
            "--all-namespaces",
            "-l", f"{LABEL_MANAGED}=true",
            "-o", "json",
        )
        items = json.loads(out).get("items", [])
        result: list[ManagedSecret] = []
        for s in items:
            labels = (s.get("metadata") or {}).get("labels") or {}
            tenant = labels.get(LABEL_TENANT)
            user = labels.get(LABEL_USER)
            if not tenant or not user:
                continue
            result.append(ManagedSecret(
                name=s["metadata"]["name"],
                namespace=s["metadata"]["namespace"],
                tenant=tenant,
                user=user,
            ))
        return result

    def namespace_exists(self, name: str) -> bool:
        proc = subprocess.run(
            ["kubectl", "get", "namespace", name],
            capture_output=True, text=True,
        )
        return proc.returncode == 0

    # --- write --------------------------------------------------------------

    def ensure_namespace(self, name: str) -> None:
        if not self.namespace_exists(name):
            self._run("create", "namespace", name)

    def apply_secret(
        self,
        *,
        namespace: str,
        name: str,
        string_data: dict[str, str],
        labels: dict[str, str] | None = None,
    ) -> None:
        """Idempotent Secret upsert. Uses `kubectl apply -f -` with a generated YAML."""
        body = {
            "apiVersion": "v1",
            "kind": "Secret",
            "metadata": {
                "name": name,
                "namespace": namespace,
                "labels": labels or {},
            },
            "type": "Opaque",
            "data": {k: base64.b64encode(v.encode()).decode() for k, v in string_data.items()},
        }
        self._run("apply", "-f", "-", stdin=yaml.safe_dump(body))

    def delete_secret(self, namespace: str, name: str) -> None:
        self._run("delete", "secret", "-n", namespace, name, "--ignore-not-found")

    def label_secret(self, namespace: str, name: str, labels: dict[str, str | None]) -> None:
        """Apply labels (or remove with value=None) to an existing Secret."""
        args = ["label", "secret", "-n", namespace, name]
        for k, v in labels.items():
            args.append(f"{k}-" if v is None else f"{k}={v}")
        args.append("--overwrite")
        self._run(*args)
