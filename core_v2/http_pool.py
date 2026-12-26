"""One shared HTTP client per process, so repeated calls to the same provider reuse open connections.

Each new client costs a TCP and TLS handshake. Reusing one client saves that time on every turn, speech-to-text
and speech output call. Tests inject a transport, so they never touch the shared client.
"""
from __future__ import annotations

import asyncio

import httpx

_shared: httpx.AsyncClient | None = None
_shared_loop: asyncio.AbstractEventLoop | None = None


def shared_client() -> httpx.AsyncClient:
    """Return the client for the running event loop. An httpx client is bound to the loop that created it, so a
    client made under one loop (for example a test runner's loop) is replaced when another loop calls in."""
    global _shared, _shared_loop
    loop = asyncio.get_running_loop()
    if _shared is None or _shared.is_closed or _shared_loop is not loop:
        _shared = httpx.AsyncClient(timeout=30.0)
        _shared_loop = loop
    return _shared


async def post(url: str, *, transport: httpx.AsyncBaseTransport | None, timeout_s: float, **kwargs) -> httpx.Response:
    """POST through the shared client, or through a one-off client when a test transport is injected."""
    if transport is None:
        return await shared_client().post(url, timeout=timeout_s, **kwargs)
    async with httpx.AsyncClient(timeout=timeout_s, transport=transport) as client:
        return await client.post(url, **kwargs)
