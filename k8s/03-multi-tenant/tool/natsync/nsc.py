"""Wrapper around the host's `nsc` binary.

Assumes `nsc` is on PATH (either installed locally with
`brew install nats-io/nats-tools/nsc` or available inside the natsync Docker
image). The platform's nsc store lives at `<repo>/_out/nsc-home`; we point
`nsc` at it via XDG env vars on every call so a user's `~/.config/nats/nsc`
is never touched.
"""

import json
import os
import shutil
import subprocess
from pathlib import Path

from .comparable import Permissions


class NscError(RuntimeError):
    pass


def perm_flags(perms: Permissions) -> list[str]:
    """Translate a Permissions dataclass into nsc --allow-*/--deny-* flags."""
    args: list[str] = []
    if perms.allow_pub:
        args += ["--allow-pub", ",".join(perms.allow_pub)]
    if perms.deny_pub:
        args += ["--deny-pub", ",".join(perms.deny_pub)]
    if perms.allow_sub:
        args += ["--allow-sub", ",".join(perms.allow_sub)]
    if perms.deny_sub:
        args += ["--deny-sub", ",".join(perms.deny_sub)]
    return args


class Nsc:
    def __init__(self, out_dir: Path, nats_host: str = "localhost", nats_port: int = 4222):
        self.out_dir = Path(out_dir).resolve()
        self.nats_host = nats_host
        self.nats_port = nats_port
        if not self.out_dir.is_dir():
            raise NscError(f"nsc store not found at {self.out_dir} (run bootstrap.sh first)")
        if shutil.which("nsc") is None:
            raise NscError(
                "nsc is not on PATH. Install with `brew install nats-io/nats-tools/nsc`, "
                "or use the natsync Docker image which bundles it."
            )

        store_home = self.out_dir / "nsc-home"
        self._env = {
            **os.environ,
            "HOME": str(store_home),
            "XDG_CONFIG_HOME": str(store_home / ".config"),
            "XDG_DATA_HOME": str(store_home / ".local"),
            "NKEYS_PATH": str(store_home / ".local/nats/nsc/keys"),
        }

    # --- low-level invocation ------------------------------------------------

    def exec(self, *args: str, check: bool = True) -> subprocess.CompletedProcess:
        """Run a single `nsc <args>` invocation."""
        proc = subprocess.run(
            ["nsc", *args],
            capture_output=True,
            text=True,
            env=self._env,
        )
        if check and proc.returncode != 0:
            raise NscError(
                f"nsc {' '.join(args)} (exit {proc.returncode})\n"
                f"stdout: {proc.stdout}\nstderr: {proc.stderr}"
            )
        return proc

    # --- read-only -----------------------------------------------------------

    def list_accounts(self) -> list[str]:
        out = self.exec("list", "accounts", "--json", check=False).stdout
        try:
            return [a["name"] for a in json.loads(out)]
        except (json.JSONDecodeError, KeyError, TypeError):
            return []

    def account_exists(self, name: str) -> bool:
        return self.describe_account(name) is not None

    def describe_account(self, name: str) -> dict | None:
        proc = self.exec("describe", "account", name, "--json", check=False)
        if proc.returncode != 0:
            return None
        try:
            return json.loads(proc.stdout)
        except json.JSONDecodeError:
            return None

    def account_has_signing_key(self, name: str) -> bool:
        desc = self.describe_account(name) or {}
        sks = (desc.get("nats") or {}).get("signing_keys") or []
        return bool(sks)

    def list_users(self, account: str) -> list[str]:
        proc = self.exec("list", "users", "--account", account, "--json", check=False)
        try:
            return [u["name"] for u in json.loads(proc.stdout)]
        except (json.JSONDecodeError, KeyError, TypeError):
            return []

    def user_exists(self, account: str, name: str) -> bool:
        return self.describe_user(account, name) is not None

    def describe_user(self, account: str, user: str) -> dict | None:
        proc = self.exec("describe", "user", "--account", account, "--name", user, "--json", check=False)
        if proc.returncode != 0:
            return None
        try:
            return json.loads(proc.stdout)
        except json.JSONDecodeError:
            return None

    # --- mutations -----------------------------------------------------------

    def add_account(self, name: str) -> None:
        self.exec("add", "account", "--name", name)

    def add_account_signing_key(self, name: str) -> None:
        self.exec("edit", "account", "--name", name, "--sk", "generate")

    def edit_account_limits(self, name: str, *, conns: int, subs: int, payload: int, data: int) -> None:
        self.exec(
            "edit", "account", "--name", name,
            "--conns", str(conns),
            "--subscriptions", str(subs),
            "--payload", str(payload),
            "--data", str(data),
        )

    def add_user(self, account: str, name: str, perms: Permissions) -> None:
        self.exec("add", "user", "--account", account, "--name", name, *perm_flags(perms))

    def edit_user_permissions(self, account: str, name: str, perms: Permissions) -> None:
        """Reset current allow/deny lists, then apply the new ones."""
        desc = self.describe_user(account, name) or {}
        nats = desc.get("nats") or {}
        pub = nats.get("pub") or {}
        sub = nats.get("sub") or {}
        current_pub = list(pub.get("allow") or []) + list(pub.get("deny") or [])
        current_sub = list(sub.get("allow") or []) + list(sub.get("deny") or [])
        if current_pub:
            self.exec(
                "edit", "user", "--account", account, "--name", name,
                "--rm", ",".join(current_pub),
                check=False,
            )
        if current_sub:
            self.exec(
                "edit", "user", "--account", account, "--name", name,
                "--rm", ",".join(current_sub),
                check=False,
            )
        new_flags = perm_flags(perms)
        if new_flags:
            self.exec("edit", "user", "--account", account, "--name", name, *new_flags)

    def generate_creds(self, account: str, user: str) -> str:
        proc = self.exec("generate", "creds", "--account", account, "--name", user)
        return proc.stdout

    def push_account(self, account: str) -> None:
        url = f"nats://{self.nats_host}:{self.nats_port}"
        self.exec("push", "-u", url, "--account", account)

    def delete_account(self, name: str) -> None:
        # --revoke marks the account as revoked locally; the resolver picks it
        # up on the next push/interval. --force skips the prompt.
        self.exec("delete", "account", "--name", name, "--revoke", "--force", check=False)

    def revoke_user(self, account: str, name: str) -> None:
        desc = self.describe_user(account, name) or {}
        pubkey = desc.get("sub")
        if not pubkey:
            return
        self.exec("revoke", "user", "--account", account, "-u", pubkey, check=False)
