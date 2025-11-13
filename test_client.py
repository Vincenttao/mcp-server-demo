# test_client.py
import asyncio
import json
import logging

import httpx
from httpx_sse import EventSource

#logging.basicConfig(level=logging.DEBUG)

JSONRPC_VERSION = "2.0"


class StreamableHTTPClient:
    """Minimal JSON-RPC 客户端，专门演示如何在 Streamable HTTP 中处理 SSE 响应。"""

    def __init__(self, url: str) -> None:
        self.url = url
        self.session_id: str | None = None
        self._client: httpx.AsyncClient | None = None
        self._next_id = 0

    async def __aenter__(self) -> "StreamableHTTPClient":
        # 读取超时设置稍长一些，避免 SSE 长连接被误判。
        timeout = httpx.Timeout(30.0, read=300.0)
        self._client = httpx.AsyncClient(timeout=timeout)
        return self

    async def __aexit__(self, *exc_info) -> None:
        if self._client:
            await self._client.aclose()
        self._client = None

    async def request(self, method: str, params: dict | None = None) -> dict:
        """发送带 id 的 JSON-RPC 请求，并等待 SSE 或 JSON 响应。"""

        req_id = self._next_id
        self._next_id += 1

        message = {
            "jsonrpc": JSONRPC_VERSION,
            "id": req_id,
            "method": method,
            "params": params or {},
        }
        response = await self._send(message, expect_response=True)
        return response

    async def notify(self, method: str, params: dict | None = None) -> None:
        """发送无 id 的通知（服务器不会返回结果）。"""

        message = {
            "jsonrpc": JSONRPC_VERSION,
            "method": method,
            "params": params or {},
        }
        await self._send(message, expect_response=False)

    async def _send(self, message: dict, expect_response: bool) -> dict:
        assert self._client is not None, "Client not initialized"

        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self.session_id:
            headers["mcp-session-id"] = self.session_id

        logging.debug("POST %s payload=%s", self.url, message)
        async with self._client.stream("POST", self.url, json=message, headers=headers) as response:
            response.raise_for_status()
            # 保存 session id，供后续请求复用
            if not self.session_id:
                sid = response.headers.get("mcp-session-id")
                if sid:
                    logging.info("Received MCP session id: %s", sid)
                    self.session_id = sid

            if not expect_response:
                await response.aread()
                return {}

            content_type = response.headers.get("Content-Type", "")
            if content_type.startswith("text/event-stream"):
                return await self._consume_sse(response, message["id"])
            else:
                payload = await response.aread()
                return self._parse_jsonrpc(payload)

    async def _consume_sse(self, response: httpx.Response, request_id: int) -> dict:
        """消费 SSE 数据流，直到拿到与 request_id 匹配的 JSON-RPC 响应。"""

        event_source = EventSource(response)
        try:
            async for event in event_source.aiter_sse():  # type: ignore[attr-defined]
                if event.event != "message":
                    continue

                payload = self._parse_jsonrpc(event.data)
                if payload.get("id") != request_id:
                    logging.debug("Received unrelated SSE message: %s", payload)
                    continue

                return payload
        finally:
            await response.aclose()

        raise RuntimeError("SSE stream closed before receiving response")

    @staticmethod
    def _parse_jsonrpc(raw: bytes | str) -> dict:
        data = json.loads(raw)
        if "error" in data:
            raise RuntimeError(f"JSON-RPC Error: {data['error']}")
        return data


async def main() -> None:
    async with StreamableHTTPClient("http://127.0.0.1:8000/mcp") as client:
        init_result = await client.request(
            "initialize",
            {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "demo-client", "version": "0.1.0"},
            },
        )
        logging.info("Initialized: %s", init_result["result"]["serverInfo"])

        await client.notify("notifications/initialized")

        tools_result = await client.request("tools/list")
        tool_names = [tool["name"] for tool in tools_result["result"]["tools"]]
        print("tools:", tool_names)

        call_result = await client.request(
            "tools/call",
            {
                "name": "detect_violation",
                "arguments": {"image_url": "https://example.com/a.jpg", "return_boxes": True},
            },
        )
        print("call result:", call_result["result"])


if __name__ == "__main__":
    asyncio.run(main())
