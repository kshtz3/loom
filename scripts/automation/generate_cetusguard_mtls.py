"""Generate local CA, server, and client certificates for CetusGuard Docker socket proxy mTLS."""
from __future__ import annotations

import datetime as dt
import ipaddress
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

REPO_ROOT = Path(__file__).resolve().parents[2]
TLS_DIR = REPO_ROOT / "config" / "tls"


def _write_key(path: Path, key: rsa.RSAPrivateKey) -> None:
    path.write_bytes(
        key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption(),
        )
    )


def _write_cert(path: Path, cert: x509.Certificate) -> None:
    path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))


def _issue_ca(now: dt.datetime) -> tuple[rsa.RSAPrivateKey, x509.Certificate]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "loom-cetusguard-ca")])
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=3650))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=False,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .sign(key, hashes.SHA256())
    )
    return key, cert


def _issue_leaf(
    *,
    ca_key: rsa.RSAPrivateKey,
    ca_cert: x509.Certificate,
    cn: str,
    usage_oid: x509.ObjectIdentifier,
    sans: list[x509.GeneralName] | None,
    now: dt.datetime,
) -> tuple[rsa.RSAPrivateKey, x509.Certificate]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    builder = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(ca_cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=825))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.ExtendedKeyUsage([usage_oid]), critical=False)
    )
    if sans:
        builder = builder.add_extension(x509.SubjectAlternativeName(sans), critical=False)
    return key, builder.sign(ca_key, hashes.SHA256())


def generate_bundle(tls_dir: Path = TLS_DIR) -> dict[str, Path]:
    """Generate ca.pem, server.pem/key, and client.pem/key inside `tls_dir`."""
    tls_dir.mkdir(parents=True, exist_ok=True)
    now = dt.datetime.now(dt.timezone.utc)
    ca_key, ca_cert = _issue_ca(now)
    server_key, server_cert = _issue_leaf(
        ca_key=ca_key,
        ca_cert=ca_cert,
        cn="loom-docker-proxy",
        usage_oid=ExtendedKeyUsageOID.SERVER_AUTH,
        sans=[
            x509.DNSName("loom-docker-proxy"),
            x509.DNSName("localhost"),
            x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
        ],
        now=now,
    )
    client_key, client_cert = _issue_leaf(
        ca_key=ca_key,
        ca_cert=ca_cert,
        cn="loom-api",
        usage_oid=ExtendedKeyUsageOID.CLIENT_AUTH,
        sans=None,
        now=now,
    )
    outputs = {
        "ca": tls_dir / "ca.pem",
        "server_cert": tls_dir / "server.pem",
        "server_key": tls_dir / "server-key.pem",
        "client_cert": tls_dir / "client.pem",
        "client_key": tls_dir / "client-key.pem",
    }
    _write_cert(outputs["ca"], ca_cert)
    _write_key(outputs["server_key"], server_key)
    _write_cert(outputs["server_cert"], server_cert)
    _write_key(outputs["client_key"], client_key)
    _write_cert(outputs["client_cert"], client_cert)
    return outputs


if __name__ == "__main__":
    bundle = generate_bundle()
    for name, path in bundle.items():
        print(f"{name}: {path}")
