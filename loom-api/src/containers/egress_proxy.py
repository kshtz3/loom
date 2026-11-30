"""Allowlisting forward proxy for sandboxes. Run with `python -m containers.egress_proxy`.

Runs as the `loom-egress-proxy` compose service, the only member of the sandbox network that also has
a route out. It supports HTTP CONNECT (HTTPS) and absolute-URI HTTP requests, and refuses everything
else. Each request carries a signed token naming the mirrors of the container's profile (egress.py).
The proxy never connects to a non-public address, so a mirror name cannot be used to reach the host or LAN.
"""
import asyncio
import logging
from urllib.parse import urlsplit

from config import settings
from containers import egress

logger = logging.getLogger("egress_proxy")
MAX_HEADER_BYTES = 16384
CONNECT_TIMEOUT = 15.0
CHUNK = 65536


def secret() -> str:
    return settings.egress_secret or settings.runner_token


async def _reply(writer: asyncio.StreamWriter, status: int, reason: str) -> None:
    body = reason.encode()
    head = f"HTTP/1.1 {status} {reason}\r\nContent-Length: {len(body)}\r\nConnection: close\r\n"
    if status == 407:
        head += 'Proxy-Authenticate: Basic realm="loom-egress"\r\n'
    writer.write(head.encode() + b"\r\n" + body)
    await writer.drain()


async def _read_head(reader: asyncio.StreamReader) -> tuple[str, dict[str, str], list[str]] | None:
    raw = await reader.readuntil(b"\r\n\r\n")
    if len(raw) > MAX_HEADER_BYTES:
        return None
    lines = raw.decode("latin-1").split("\r\n")
    headers, order = {}, []
    for line in lines[1:]:
        name, sep, value = line.partition(":")
        if sep:
            headers[name.strip().lower()] = value.strip()
            order.append(line)
    return lines[0], headers, order


async def _public_address(host: str, port: int) -> str | None:
    infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=1)
    addresses = [info[4][0] for info in infos]
    if not addresses or not all(egress.is_public_address(a) for a in addresses):
        return None
    return addresses[0]


async def _pipe(source: asyncio.StreamReader, sink: asyncio.StreamWriter) -> None:
    try:
        while data := await source.read(CHUNK):
            sink.write(data)
            await sink.drain()
    except (ConnectionError, asyncio.CancelledError):
        pass
    finally:
        sink.close()


async def _tunnel(reader, writer, host: str, port: int, first: bytes = b"") -> None:
    address = await _public_address(host, port)
    if address is None:
        await _reply(writer, 403, "destination is not a public address")
        return
    upstream_reader, upstream_writer = await asyncio.wait_for(asyncio.open_connection(address, port), CONNECT_TIMEOUT)
    if first:
        upstream_writer.write(first)
    else:
        writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
    await writer.drain()
    await asyncio.gather(_pipe(reader, upstream_writer), _pipe(upstream_reader, writer))


async def _dispatch(reader, writer, request_line: str, headers: dict[str, str], order: list[str]) -> None:
    method, _, rest = request_line.partition(" ")
    target = rest.rpartition(" ")[0]
    auth = headers.get("proxy-authorization")
    if method == "CONNECT":
        host, _, port_text = target.rpartition(":")
        port = int(port_text) if port_text.isdigit() else 0
        status, reason = egress.decide(secret(), auth, host, port)
        if status != 200:
            await _reply(writer, status, reason)
            return
        await _tunnel(reader, writer, host, port)
        return
    parts = urlsplit(target)
    if parts.scheme != "http" or not parts.hostname:
        await _reply(writer, 400, "only absolute http URLs and CONNECT are supported")
        return
    port = parts.port or 80
    status, reason = egress.decide(secret(), auth, parts.hostname, port)
    if status != 200:
        await _reply(writer, status, reason)
        return
    path = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    kept = [line for line in order if not line.lower().startswith(("proxy-", "connection:"))]
    head = "\r\n".join([f"{method} {path} HTTP/1.1", *kept, "Connection: close"]) + "\r\n\r\n"
    await _tunnel(reader, writer, parts.hostname, port, first=head.encode("latin-1"))


async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        parsed = await asyncio.wait_for(_read_head(reader), CONNECT_TIMEOUT)
        if parsed is None:
            await _reply(writer, 431, "request header too large")
        elif parsed[0].startswith("GET /health "):
            await _reply(writer, 200, "ok")
        else:
            await _dispatch(reader, writer, *parsed)
    except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, asyncio.TimeoutError, ConnectionError, OSError):
        logger.info("egress request ended early", exc_info=True)
    finally:
        writer.close()


async def serve(port: int) -> None:
    server = await asyncio.start_server(handle, "0.0.0.0", port, limit=MAX_HEADER_BYTES)
    logger.info("egress proxy listening on %s", port)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    asyncio.run(serve(settings.egress_proxy_port))
