"""Small synchronous test adapter using httpx's async ASGI transport.

Starlette's TestClient hangs with the installed Python 3.14 / Starlette /
httpx2 combination before the ASGI app receives requests. Application routes
are exercised directly through ASGITransport instead; no server or network is
started. The app has no lifespan startup/shutdown hooks.
"""
import asyncio

import httpx


class SyncASGIClient:
    def __init__(self, app):
        self.app = app

    def request(self, method, url, **kwargs):
        async def send():
            transport = httpx.ASGITransport(app=self.app)
            async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
                return await client.request(method, url, **kwargs)
        return asyncio.run(send())

    def get(self, url, **kwargs):
        return self.request("GET", url, **kwargs)

    def post(self, url, **kwargs):
        return self.request("POST", url, **kwargs)
