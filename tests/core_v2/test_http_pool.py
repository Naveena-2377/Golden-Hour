"""Shared HTTP client must follow the running event loop. No network. Owner: M1."""
import asyncio

from core_v2 import http_pool


async def _client():
    return http_pool.shared_client()


def test_shared_client_is_reused_within_one_loop():
    async def both():
        return http_pool.shared_client(), http_pool.shared_client()
    a, b = asyncio.run(both())
    assert a is b


def test_shared_client_is_replaced_for_a_new_loop():
    first = asyncio.run(_client())
    second = asyncio.run(_client())
    assert first is not second
    assert not second.is_closed
