"""Host-side Podman orchestrator for `task uc:check-reader` (Phase 4 OIDC governance).

Design: uses Python stdlib + `openssl` CLI + `podman` CLI (zero external Python dependencies)
so `task uc:check-reader` runs with `python3 -sE` without uv or PyJWT. Generates an ephemeral
RSA-2048 keypair in a temporary directory (wiped on exit), serves OIDC discovery and JWKS
inside contextbase-uc's network namespace at UC_ISSUER, mounts only the allowed Iceberg table
directories read-only into a hardened --read-only container on an --internal network, drives
the live REVOKE SELECT checkpoint, and tears down all disposable resources in ExitStack.
"""

from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.parse import unquote, urlencode, urlsplit
from urllib.request import Request, urlopen
from uuid import uuid4

from uc_check import ALLOWED_TABLES, RESTRICTED_TABLE
from uc_reader import READER

LAB = Path(__file__).resolve().parents[2]


def _env(name: str) -> str:
    value = os.environ.get(name)
    if not value:
        raise SystemExit(f"Missing {name}. Run task uc:check-reader with Varlock.")
    return value


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


# Generate an ephemeral RSA-2048 keypair in `tmpdir` (mode 0600) and return `(key_path, jwk)`.
# Teacher: RFC 7517/7518 RSA JWKs carry the big-endian public modulus (`n`) and standard public
# exponent 65537 (`e`, 0x010001), both base64url-encoded without `=` padding.
def generate_rsa_and_jwk(tmpdir: Path) -> tuple[Path, dict[str, str]]:
    priv = tmpdir / "oidc-priv.pem"
    subprocess.run(
        ["openssl", "genrsa", "-out", str(priv), "2048"],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    os.chmod(priv, 0o600)
    mod_out = subprocess.check_output(
        ["openssl", "rsa", "-in", str(priv), "-noout", "-modulus"],
        text=True,
        stderr=subprocess.DEVNULL,
    ).strip()
    if not mod_out.startswith("Modulus="):
        raise RuntimeError(f"Unexpected openssl modulus output: {mod_out}")
    n_bytes = bytes.fromhex(mod_out.split("=", 1)[1])
    e_bytes = (65537).to_bytes(3, "big")
    jwk = {
        "kty": "RSA",
        "use": "sig",
        "alg": "RS256",
        "kid": uuid4().hex,
        "n": _b64url(n_bytes),
        "e": _b64url(e_bytes),
    }
    return priv, jwk


def sign_rs256_jwt(priv: Path, kid: str, claims: dict[str, Any]) -> str:
    header = {"alg": "RS256", "typ": "JWT", "kid": kid}
    signing_input = (
        f"{_b64url(json.dumps(header, separators=(',', ':')).encode())}."
        f"{_b64url(json.dumps(claims, separators=(',', ':')).encode())}"
    )
    sig = subprocess.check_output(
        ["openssl", "dgst", "-sha256", "-sign", str(priv)],
        input=signing_input.encode("ascii"),
        stderr=subprocess.DEVNULL,
    )
    return f"{signing_input}.{_b64url(sig)}"


# Issue a short-lived (120s) RS256 OIDC JWT for `READER` targeting `audience`.
def issue_oidc_token(priv: Path, kid: str, issuer: str, audience: str) -> str:
    now = int(time.time())
    return sign_rs256_jwt(
        priv,
        kid,
        {
            "iss": issuer,
            "aud": audience,
            "sub": READER,
            "email": READER,
            "iat": now,
            "exp": now + 120,
        },
    )


# Convert a local `file:///...` Unity Catalog storage_location URI to a resolved host Path.
def file_uri_to_path(uri: str) -> Path:
    parsed = urlsplit(uri)
    if parsed.scheme != "file" or not parsed.path:
        raise ValueError(f"Expected file:// storage URI, got {uri!r}")
    return Path(unquote(parsed.path)).resolve()


def podman(*args: str, check: bool = True, **kwargs: Any) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["podman", *args], check=check, text=True, **kwargs)


# Return the response object or an empty dict for an empty or non-object reply.
# On HTTP errors, exit with the status and the first 300 characters of the response.
def admin_api(
    endpoint: str,
    token: str,
    path: str,
    *,
    method: str = "GET",
    body: dict[str, Any] | None = None,
) -> dict[str, Any]:
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    data = json.dumps(body).encode() if body is not None else None
    req = Request(f"{endpoint}{path}", data=data, headers=headers, method=method)
    try:
        with urlopen(req, timeout=15) as resp:
            raw = resp.read().decode("utf-8", errors="replace").strip()
            if not raw:
                return {}
            parsed = json.loads(raw)
            return parsed if isinstance(parsed, dict) else {}
    except HTTPError as exc:
        raise SystemExit(
            f"{method} {path}: HTTP {exc.code}: {exc.read().decode('utf-8', errors='replace')[:300]}"
        ) from None


# Grant or revoke Unity Catalog privileges for `READER` on one catalog, schema, or table.
def patch_grants(
    endpoint: str,
    token: str,
    kind: str,
    name: str,
    *,
    add: list[str] | None = None,
    remove: list[str] | None = None,
) -> None:
    change: dict[str, Any] = {"principal": READER}
    if add:
        change["add"] = add
    if remove:
        change["remove"] = remove
    admin_api(
        endpoint,
        token,
        f"/api/2.1/unity-catalog/permissions/{kind}/{name}",
        method="PATCH",
        body={"changes": [change]},
    )


# Create `READER` if missing or re-enable it if inactive.
def ensure_reader_user(endpoint: str, token: str) -> None:
    query = urlencode({"filter": f'emails.value eq "{READER}"'})
    existing = admin_api(endpoint, token, f"/api/1.0/unity-control/scim2/Users?{query}")
    resources = existing.get("Resources") or []
    if resources:
        user = resources[0]
        # UC OSS soft-deletes SCIM users to active=false; re-enable idempotently via PUT.
        if not user.get("active", True):
            uid = str(user["id"])
            admin_api(
                endpoint,
                token,
                f"/api/1.0/unity-control/scim2/Users/{uid}",
                method="PUT",
                body={
                    "id": uid,
                    "active": True,
                    "displayName": "contextbase-reader",
                    "emails": [{"value": READER, "primary": True}],
                },
            )
        return
    admin_api(
        endpoint,
        token,
        "/api/1.0/unity-control/scim2/Users",
        method="POST",
        body={"displayName": "contextbase-reader", "emails": [{"value": READER, "primary": True}]},
    )


# Confirm the restricted directory exists on the host too. Otherwise its
# absence in the reader container would tell us nothing about the mounts.
def resolve_table_paths(
    endpoint: str, admin_token: str, catalog: str, schema: str
) -> dict[str, Path]:
    paths: dict[str, Path] = {}
    for name in (*ALLOWED_TABLES, RESTRICTED_TABLE):
        meta = admin_api(
            endpoint, admin_token, f"/api/2.1/unity-catalog/tables/{catalog}.{schema}.{name}"
        )
        paths[name] = file_uri_to_path(meta["storage_location"])
        if not paths[name].is_dir():
            raise SystemExit(f"Missing Iceberg table directory for {name}: {paths[name]}")
    return paths


# Set the grants this check exercises. Remove SELECT on tariffs, but leave
# unrelated grants alone. Cleanup reapplies this policy, not a saved grant list.
def apply_least_privilege_grants(
    endpoint: str, admin_token: str, catalog: str, schema: str
) -> None:
    patch_grants(
        endpoint,
        admin_token,
        "table",
        f"{catalog}.{schema}.{RESTRICTED_TABLE}",
        remove=["SELECT"],
    )
    for kind, name, privs in (
        ("catalog", catalog, ["USE CATALOG"]),
        ("schema", f"{catalog}.{schema}", ["USE SCHEMA"]),
        *[("table", f"{catalog}.{schema}.{table}", ["SELECT"]) for table in ALLOWED_TABLES],
    ):
        patch_grants(endpoint, admin_token, kind, name, add=privs)


# Create a disposable --internal network, attach Unity Catalog as `uc`, and start the local OIDC
# issuer inside `uc_container`'s network namespace. Registers all teardown callbacks on `cleanup`.
def start_oidc_issuer(
    cleanup: ExitStack,
    image: str,
    uc_container: str,
    uc_issuer: str,
    uc_audience: str,
    jwk: dict[str, str],
) -> str:
    network = f"{uc_audience}-uc-{jwk['kid'][:8]}"
    issuer_name = f"{network}-issuer"
    podman("network", "create", "--internal", network, stdout=subprocess.DEVNULL)
    cleanup.callback(podman, "network", "rm", "-f", network, check=False, stdout=subprocess.DEVNULL)
    podman("network", "connect", "--alias", "uc", network, uc_container)
    cleanup.callback(
        podman, "network", "disconnect", "-f", network, uc_container, check=False, stdout=subprocess.DEVNULL
    )

    # Why: Unity Catalog fetches `UC_ISSUER` on loopback inside its own network namespace, so
    # sharing `container:{uc_container}` exposes discovery and JWKS without a host port.
    podman(
        "run",
        "-d",
        "--rm",
        "--name",
        issuer_name,
        "--network",
        f"container:{uc_container}",
        image,
        "issuer",
        uc_issuer,
        json.dumps(jwk),
        stdout=subprocess.DEVNULL,
    )
    cleanup.callback(podman, "rm", "-f", "--ignore", issuer_name, check=False, stdout=subprocess.DEVNULL)
    for _ in range(20):
        ready = podman(
            "exec",
            issuer_name,
            "python",
            "-c",
            f"from urllib.request import urlopen; urlopen('{uc_issuer}/jwks', timeout=1).close()",
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if ready.returncode == 0:
            return network
        time.sleep(0.25)
    raise SystemExit("Local OIDC issuer did not become ready")


# Keep the admin token on the host. The reader signals when its connection
# is warm and waits for the host to revoke SELECT before it queries again.
def run_isolated_reader(
    image: str,
    network: str,
    table_paths: dict[str, Path],
    init_payload: dict[str, str],
    endpoint: str,
    admin_token: str,
) -> None:
    mounts: list[str] = []
    for name in ALLOWED_TABLES:
        path = str(table_paths[name])
        mounts.extend(["--volume", f"{path}:{path}:ro"])

    # Why: `--read-only` blocks root-filesystem writes, so `/var/log/contextbase-uc` gets a
    # private 0700 tmpfs owned by the container user (`,U`) for the 0600 JSONL audit log.
    cmd = [
        "podman",
        "run",
        "--rm",
        "-i",
        "--network",
        network,
        "--http-proxy=false",
        "--read-only",
        "--cap-drop=all",
        "--security-opt=no-new-privileges",
        "--mount",
        "type=tmpfs,destination=/var/log/contextbase-uc,tmpfs-mode=0700,U",
        *mounts,
        image,
        "check",
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
    assert proc.stdin and proc.stdout
    try:
        proc.stdin.write(json.dumps(init_payload) + "\n")
        proc.stdin.flush()

        # Checklist: keep `init_payload` keys and checkpoint names (`revoke-services`) aligned
        # with `exec/uc/uc_check.py:run_check` and `_verify_revocation`.
        for line in proc.stdout:
            msg = json.loads(line)
            if msg.get("checkpoint") == "revoke-services":
                patch_grants(
                    endpoint,
                    admin_token,
                    "table",
                    f"{init_payload['catalog']}.{init_payload['schema']}.services",
                    remove=["SELECT"],
                )
                proc.stdin.write(json.dumps({"ok": True}) + "\n")
                proc.stdin.flush()
            else:
                raise SystemExit(f"Unexpected checkpoint from reader: {msg}")
    finally:
        proc.stdin.close()
        rc = proc.wait(timeout=60)
    if rc != 0:
        raise SystemExit(f"Isolated reader check failed with exit code {rc}")


def run_reader_check(image: str) -> None:
    uc_port = _env("UC_PORT")
    uc_issuer = _env("UC_ISSUER")
    uc_audience = _env("UC_AUDIENCE")
    uc_home = LAB / _env("UC_HOME")
    uc_container = _env("UC_CONTAINER")
    uc_catalog = _env("UC_CATALOG")
    uc_schema = _env("UC_SCHEMA")
    endpoint = f"http://127.0.0.1:{uc_port}"

    if podman("container", "exists", uc_container, check=False).returncode != 0:
        raise SystemExit(f"{uc_container} is not running. Run task pg:serve and task uc:up first.")
    token_path = uc_home / "etc/conf/token.txt"
    if not token_path.is_file():
        raise SystemExit(f"Missing {token_path}. Run task uc:up first.")
    admin_token = token_path.read_text().strip()
    table_paths = resolve_table_paths(endpoint, admin_token, uc_catalog, uc_schema)

    with ExitStack() as cleanup:
        tmpdir = Path(cleanup.enter_context(tempfile.TemporaryDirectory(prefix="cb-uc-oidc-")))
        priv, jwk = generate_rsa_and_jwk(tmpdir)
        ensure_reader_user(endpoint, admin_token)
        # Restore SELECT on services even if a check fails after revocation.
        apply_least_privilege_grants(endpoint, admin_token, uc_catalog, uc_schema)
        cleanup.callback(apply_least_privilege_grants, endpoint, admin_token, uc_catalog, uc_schema)

        network = start_oidc_issuer(cleanup, image, uc_container, uc_issuer, uc_audience, jwk)
        run_isolated_reader(
            image,
            network,
            table_paths,
            {
                "subject_token": issue_oidc_token(priv, jwk["kid"], uc_issuer, uc_audience),
                "wrong_audience_token": issue_oidc_token(priv, jwk["kid"], uc_issuer, "wrong-audience"),
                "tariffs_path": str(table_paths[RESTRICTED_TABLE]),
                "catalog": uc_catalog,
                "schema": uc_schema,
            },
            endpoint,
            admin_token,
        )
    print("ALL_UC_READER_CHECKS_PASSED")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: uc_runner.py READER_IMAGE")
    run_reader_check(sys.argv[1])
