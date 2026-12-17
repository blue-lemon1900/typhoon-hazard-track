"""验证 HTTP 服务的响应格式。"""

import unittest

import httpx

from typhoon_hazard_track.api import app


class ApiTests(unittest.IsolatedAsyncioTestCase):
    async def test_health(self):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test"
        ) as client:
            response = await client.get("/health")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["content-type"], "application/json")
        self.assertEqual(response.json(), {"status": "ok"})
