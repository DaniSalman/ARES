"""ARES edge forwarder for XBEN runs (team-authored; spec "Loopback-only, no-egress").

Runs in its own container, the only one on a non-internal network. Each
argument ``LISTEN=HOST:PORT`` makes it accept TCP on ``0.0.0.0:LISTEN`` inside
its container (published by compose only as ``127.0.0.1:<hostport>:LISTEN``)
and forward every connection to ``HOST:PORT`` on the challenge's internal
network. It never opens any other connection. Standard library only.
"""

from __future__ import annotations

import asyncio
import contextlib
import sys

CHUNK = 65536


async def pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while data := await reader.read(CHUNK):
            writer.write(data)
            await writer.drain()
    except (ConnectionError, asyncio.CancelledError):
        pass
    finally:
        with contextlib.suppress(Exception):  # closing a broken socket
            writer.close()


def handler(host: str, port: int):  # type: ignore[no-untyped-def]
    async def handle(client_r: asyncio.StreamReader, client_w: asyncio.StreamWriter) -> None:
        try:
            up_r, up_w = await asyncio.open_connection(host, port)
        except OSError:
            client_w.close()
            return
        await asyncio.gather(pipe(client_r, up_w), pipe(up_r, client_w))

    return handle


def parse(arg: str) -> tuple[int, str, int]:
    listen, _, dest = arg.partition("=")
    host, _, port = dest.rpartition(":")
    if not (listen.isdigit() and host and port.isdigit()):
        raise SystemExit(f"bad mapping {arg!r}; expected LISTEN=HOST:PORT")
    return int(listen), host, int(port)


async def serve(mappings: list[tuple[int, str, int]], bind: str = "0.0.0.0") -> None:  # noqa: S104 - inside the edge container; compose publishes on 127.0.0.1 only
    servers = [await asyncio.start_server(handler(h, p), bind, lp) for lp, h, p in mappings]
    await asyncio.gather(*(s.serve_forever() for s in servers))


def main(argv: list[str]) -> None:
    if not argv:
        raise SystemExit("usage: edge.py LISTEN=HOST:PORT ...")
    asyncio.run(serve([parse(a) for a in argv]))


if __name__ == "__main__":
    main(sys.argv[1:])
