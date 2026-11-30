"""Connection to the Docker Engine through the least-privilege socket proxy (ADR-009).

loom-api never mounts /var/run/docker.sock. It talks to `loom-docker-proxy` over an internal network,
and the proxy forwards only the container, image, network, volume and exec endpoints. This module
refuses endpoints that name a local socket or named pipe, so a misconfiguration cannot silently
fall back to the raw socket.
"""
from typing import Any

from config import settings
from lib.exceptions import LoomError, ValidationFailed

# Scheme allowlist for the Docker endpoint; nothing is fetched here.
ALLOWED_SCHEMES = frozenset({"tcp", "http", "https", "ssh"})


class EngineUnavailable(LoomError):
    """The Docker engine (or its proxy) could not be reached."""

    status_code = 503
    code = "docker_unavailable"
    retryable = True


def check_endpoint(base_url: str) -> str:
    """Return the endpoint when it is a network address. Unix sockets and named pipes are refused."""
    text = (base_url or "").strip()
    scheme, separator, _ = text.partition("://")
    if not separator or scheme.lower() not in ALLOWED_SCHEMES:
        raise ValidationFailed("docker endpoint must be a tcp or ssh address, not a local socket", field="docker_host")
    return text


def connect(base_url: str | None = None) -> Any:
    """Build a docker-py client for the configured proxy (or the given remote host) and verify it answers."""
    endpoint = check_endpoint(base_url or settings.docker_host)
    try:
        import docker  # imported here so modules that only need labels and policy load without the SDK
        client = docker.DockerClient(base_url=endpoint, timeout=settings.docker_timeout_seconds)
        client.ping()
    except ImportError as exc:
        raise EngineUnavailable("the docker SDK is not installed") from exc
    except Exception as exc:  # docker-py raises DockerException, requests and urllib3 errors
        raise EngineUnavailable(f"docker engine unreachable at {endpoint}: {type(exc).__name__}") from exc
    return client
