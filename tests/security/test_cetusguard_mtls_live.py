"""Adversarial verification of CetusGuard mTLS and default-deny rules."""
from __future__ import annotations

import datetime as dt
import socket
import ssl
import sys
from pathlib import Path

import httpx
import pytest
import yaml
from cryptography import x509
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from cryptography.x509.oid import ExtendedKeyUsageOID

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from hygiene.tests.test_compose_cetusguard import _compiled_rules  # noqa: E402

COMPOSE_FILE = REPO_ROOT / "docker-compose.yml"
TLS_DIR = REPO_ROOT / "config" / "tls"
PROXY_HOST = "loom-docker-proxy"
PROXY_PORT = 2375

FORBIDDEN_PATHS = (
    "/archive",
    "/export",
    "/top",
    "/commit",
    "/build",
    "/secrets",
    "/swarm",
)

FORBIDDEN_REQUESTS = (
    ("GET", "/containers/test/archive"),
    ("HEAD", "/containers/test/archive"),
    ("PUT", "/containers/test/archive"),
    ("GET", "/v1.45/containers/test/archive?path=/etc"),
    ("GET", "/containers/test/export"),
    ("GET", "/v1.45/containers/test/export"),
    ("GET", "/containers/test/top"),
    ("POST", "/commit"),
    ("POST", "/build"),
    ("GET", "/secrets"),
    ("POST", "/secrets/create"),
    ("GET", "/swarm"),
    ("POST", "/swarm/init"),
)


def _load_proxy_service() -> dict[str, object]:
    """Load the loom-docker-proxy service definition from docker-compose.yml."""
    compose = yaml.safe_load(COMPOSE_FILE.read_text(encoding="utf-8"))
    assert isinstance(compose, dict)
    services = compose.get("services")
    assert isinstance(services, dict)
    proxy = services.get("loom-docker-proxy")
    assert isinstance(proxy, dict)
    return proxy


def _load_cert(path: Path) -> x509.Certificate:
    """Parse a PEM-encoded X.509 certificate from disk."""
    return x509.load_pem_x509_certificate(path.read_bytes())


def _verify_signed_by(leaf: x509.Certificate, ca: x509.Certificate) -> None:
    """Assert that `leaf` was issued and cryptographically signed by `ca`."""
    assert leaf.issuer == ca.subject
    ca_pub = ca.public_key()
    hash_alg = leaf.signature_hash_algorithm
    if isinstance(ca_pub, rsa.RSAPublicKey):
        assert hash_alg is not None
        ca_pub.verify(
            leaf.signature,
            leaf.tbs_certificate_bytes,
            padding.PKCS1v15(),
            hash_alg,
        )
        return
    if isinstance(ca_pub, ec.EllipticCurvePublicKey):
        assert hash_alg is not None
        ca_pub.verify(
            leaf.signature,
            leaf.tbs_certificate_bytes,
            ec.ECDSA(hash_alg),
        )
        return
    pytest.fail(f"Unsupported CA public key type: {type(ca_pub).__name__}")


def _assert_cert_valid_now(
    cert: x509.Certificate,
    now: dt.datetime,
    label: str,
) -> None:
    """Assert certificate validity window includes `now`."""
    assert cert.not_valid_before_utc <= now <= cert.not_valid_after_utc, (
        f"{label} certificate expired or not yet valid: "
        f"{cert.not_valid_before_utc} .. {cert.not_valid_after_utc}"
    )


def _require_tls_files() -> dict[str, Path]:
    """Return TLS certificate and key paths, or skip cleanly when absent."""
    files = {
        "ca": TLS_DIR / "ca.pem",
        "server": TLS_DIR / "server.pem",
        "client": TLS_DIR / "client.pem",
        "client_key": TLS_DIR / "client-key.pem",
    }
    missing = [name for name, path in files.items() if not path.is_file()]
    if missing:
        pytest.skip(f"CetusGuard TLS material missing in config/tls: {', '.join(missing)}")
    return files


def _require_live_proxy() -> None:
    """Skip cleanly when loom-docker-proxy:2375 is unreachable from this runner."""
    try:
        with socket.create_connection((PROXY_HOST, PROXY_PORT), timeout=2.0):
            return
    except OSError as exc:
        pytest.skip(f"{PROXY_HOST}:{PROXY_PORT} unreachable from this environment: {exc}")


def test_compose_cetusguard_hardening_and_default_deny_invariants() -> None:
    """Verify loom-docker-proxy compose hardening, mTLS env vars, and denied endpoints."""
    proxy = _load_proxy_service()
    image = str(proxy.get("image", ""))
    assert "cetusguard" in image.lower()
    assert proxy.get("read_only") is True

    cap_drop = proxy.get("cap_drop")
    assert isinstance(cap_drop, list) and "ALL" in cap_drop

    security_opt = proxy.get("security_opt")
    assert isinstance(security_opt, list) and "no-new-privileges:true" in security_opt

    env = proxy.get("environment")
    assert isinstance(env, dict)
    for var_name in (
        "CETUSGUARD_FRONTEND_TLS_CACERT",
        "CETUSGUARD_FRONTEND_TLS_CERT",
        "CETUSGUARD_FRONTEND_TLS_KEY",
    ):
        assert var_name in env

    rules_raw = str(env.get("CETUSGUARD_RULES", ""))
    rule_lines = [
        line.strip()
        for line in rules_raw.splitlines()
        if line.strip() and not line.strip().startswith("!")
    ]
    assert rule_lines
    for forbidden in FORBIDDEN_PATHS:
        assert not any(forbidden in line for line in rule_lines), forbidden

    compiled = _compiled_rules()
    assert compiled

    def is_allowed(method: str, target: str) -> bool:
        return any(method in methods and rx.fullmatch(target) for methods, rx in compiled)

    assert is_allowed("GET", "/_ping")
    for method, target in FORBIDDEN_REQUESTS:
        assert not is_allowed(method, target), (method, target)


def test_cetusguard_certificate_chain_and_ekus() -> None:
    """Verify CA BasicConstraints, leaf signatures, EKUs, and non-expired dates."""
    files = _require_tls_files()
    ca_cert = _load_cert(files["ca"])
    server_cert = _load_cert(files["server"])
    client_cert = _load_cert(files["client"])

    now = dt.datetime.now(dt.timezone.utc)
    _assert_cert_valid_now(ca_cert, now, "ca")
    _assert_cert_valid_now(server_cert, now, "server")
    _assert_cert_valid_now(client_cert, now, "client")

    ca_bc = ca_cert.extensions.get_extension_for_class(x509.BasicConstraints).value
    assert ca_bc.ca is True

    _verify_signed_by(server_cert, ca_cert)
    server_bc = server_cert.extensions.get_extension_for_class(x509.BasicConstraints).value
    assert server_bc.ca is False
    server_eku = server_cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    assert ExtendedKeyUsageOID.SERVER_AUTH in server_eku

    _verify_signed_by(client_cert, ca_cert)
    client_bc = client_cert.extensions.get_extension_for_class(x509.BasicConstraints).value
    assert client_bc.ca is False
    client_eku = client_cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    assert ExtendedKeyUsageOID.CLIENT_AUTH in client_eku


def test_live_cetusguard_mtls_handshake_and_default_deny() -> None:
    """Probe live CetusGuard: reject plain HTTP/unauthenticated TLS, allow mTLS _ping, block archive."""
    files = _require_tls_files()
    _require_live_proxy()

    http_url = f"http://{PROXY_HOST}:{PROXY_PORT}"
    https_url = f"https://{PROXY_HOST}:{PROXY_PORT}"

    # 1. Plain HTTP without TLS or client cert must be rejected.
    try:
        plain_resp = httpx.get(f"{http_url}/_ping", timeout=3.0)
        assert plain_resp.status_code >= 400
    except httpx.HTTPError:
        pass

    # 2. TLS without a client certificate must fail mutual-TLS handshake.
    unauth_ctx = ssl.create_default_context(cafile=str(files["ca"]))
    with pytest.raises((ssl.SSLError, httpx.HTTPError)):
        httpx.get(f"{https_url}/_ping", verify=unauth_ctx, timeout=3.0)

    # 3. Valid mTLS client cert succeeds on /_ping and is blocked (403) on /containers/test/archive.
    mtls_ctx = ssl.create_default_context(cafile=str(files["ca"]))
    mtls_ctx.load_cert_chain(certfile=str(files["client"]), keyfile=str(files["client_key"]))

    ping_resp = httpx.get(f"{https_url}/_ping", verify=mtls_ctx, timeout=3.0)
    assert ping_resp.status_code == 200
    assert ping_resp.text.strip() == "OK"

    archive_resp = httpx.get(f"{https_url}/containers/test/archive", verify=mtls_ctx, timeout=3.0)
    assert archive_resp.status_code == 403
