# Copyright (c) 2026 Beijing Volcano Engine Technology Co., Ltd.
# SPDX-License-Identifier: AGPL-3.0
"""Tests for the MCP endpoint's `server/discover` handling (2026-07-28 spec, SEP-2575).

`server/discover` is an official MCP method: a sessionless capability probe that
replaces the initialize handshake for 2026-07-28-era clients. Before the mcp 2.x
upgrade the installed 1.x SDK rejected it with -32602 and logged a flood of
validation-error warnings.
"""

import json
from typing import Any

import httpx

from openviking.server.mcp_endpoint import mcp_lifespan


def _jsonrpc_body(response: httpx.Response) -> dict[str, Any]:
    """Extract the JSON-RPC message from a streamable-HTTP response.

    The transport defaults to SSE responses, so the body may be either raw JSON
    or an ``event: message\\ndata: {...}`` frame.
    """
    text = response.text.strip()
    if text.startswith("{"):
        return json.loads(text)
    for line in text.splitlines():
        if line.startswith("data:"):
            return json.loads(line[len("data:") :].strip())
    raise AssertionError(f"no data frame in MCP response: {text[:200]}")


async def test_server_discover_served_and_tools_list_unaffected(app):
    """server/discover returns the 2026-07-28 discovery result and tools/list keeps working.

    Both requests share one MCP lifespan: the module-level session manager runs
    once per process (StreamableHTTPSessionManager.run() is single-use).
    """
    async with mcp_lifespan():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:

            async def post(payload: dict, modern: bool = False) -> dict[str, Any]:
                headers = {"Accept": "application/json, text/event-stream"}
                if modern:
                    # Era routing in the stateless transport is header-only: a
                    # 2026-07-28 client declares itself via these headers
                    # (streamable_http_manager._handle_request; the ladder in
                    # shared/inbound.py also cross-checks Mcp-Method against
                    # the body's method). Same headers ClientSession
                    # `send_discover` stamps (client/session.py).
                    headers["mcp-protocol-version"] = "2026-07-28"
                    headers["mcp-method"] = payload["method"]
                response = await client.post("/mcp", json=payload, headers=headers)
                assert response.status_code == 200, response.text
                return _jsonrpc_body(response)

            # tools/list: the classic path must not regress.
            body = await post(
                {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
            )
            assert "result" in body, body
            assert len(body["result"]["tools"]) > 0

            # server/discover: the 2026-07-28 sessionless capability probe. The
            # modern envelope declares its era via the `Mcp-Protocol-Version`
            # header (era routing in the stateless transport is header-only)
            # and must carry the reserved `_meta` keys protocolVersion and
            # clientCapabilities — the same shape the SDK's ClientSession
            # `send_discover` sends (client/_probe.py).
            body = await post(
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "server/discover",
                    "params": {
                        "_meta": {
                            "io.modelcontextprotocol/protocolVersion": "2026-07-28",
                            "io.modelcontextprotocol/clientInfo": {"name": "test-probe", "version": "1.0.0"},
                            "io.modelcontextprotocol/clientCapabilities": {},
                        }
                    },
                },
                modern=True,
            )
            assert "error" not in body, body
            result = body["result"]
            # Wire shape per the 2026-07-28 spec: supportedVersions, capabilities, resultType.
            assert "2026-07-28" in result["supportedVersions"]
            assert "tools" in result["capabilities"]
            assert result["resultType"] == "complete"
