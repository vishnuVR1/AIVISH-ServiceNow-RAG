from __future__ import annotations

import asyncio
import base64
from typing import Any

from .config import MCPConfig, MCPServerConfig
from .permissions import PermissionPolicy

try:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client
    from mcp.client.streamable_http import streamable_http_client
except ImportError:
    ClientSession = None
    StdioServerParameters = None
    stdio_client = None
    streamable_http_client = None


class MCPClientManager:
    def __init__(self, config: MCPConfig):
        self.config = config
        self._sessions: dict[str, Any] = {}
        self._contexts: dict[str, Any] = {}
        self._lock = asyncio.Lock()
        self.policy = PermissionPolicy({name: set(server.allowed_tools) for name, server in config.servers.items()})

    async def _connect(self, server: MCPServerConfig):
        if ClientSession is None:
            raise RuntimeError("MCP SDK is not installed")
        if server.transport == "stdio":
            if not server.command:
                raise ValueError(f"stdio server '{server.name}' requires command")
            context = stdio_client(StdioServerParameters(command=server.command, args=list(server.args), env=None))
            read_stream, write_stream = await context.__aenter__()
        else:
            if not server.url:
                raise ValueError(f"HTTP server '{server.name}' requires URL")
            headers = None
            if server.auth_type == "bearer" and server.token:
                headers = {"Authorization": f"Bearer {server.token}"}
            elif server.auth_type == "basic" and server.token:
                credentials = base64.b64encode(f":{server.token}".encode("ascii")).decode("ascii")
                headers = {"Authorization": f"Basic {credentials}"}
            context = streamable_http_client(server.url, headers=headers)
            read_stream, write_stream, _ = await context.__aenter__()
        session = ClientSession(read_stream, write_stream)
        await session.__aenter__()
        await session.initialize()
        self._contexts[server.name] = (context, session)
        self._sessions[server.name] = session
        return session

    async def session(self, server_name: str):
        server = self.config.servers.get(server_name)
        if not server or not server.enabled:
            raise RuntimeError(f"MCP server '{server_name}' is not enabled")
        async with self._lock:
            return self._sessions.get(server_name) or await self._connect(server)

    async def list_tools(self, server_name: str) -> list[str]:
        response = await (await self.session(server_name)).list_tools()
        return [tool.name for tool in response.tools]

    async def call_tool(self, server_name: str, tool_name: str, arguments: dict[str, Any] | None = None) -> Any:
        self.policy.assert_allowed(server_name, tool_name)
        server = self.config.servers[server_name]
        response = await asyncio.wait_for((await self.session(server_name)).call_tool(tool_name, arguments or {}), timeout=server.timeout_seconds)
        structured = getattr(response, "structuredContent", None)
        if structured is not None:
            return structured
        return getattr(response, "content", response)

    async def close(self) -> None:
        for context, session in list(self._contexts.values()):
            try:
                await session.__aexit__(None, None, None)
            finally:
                await context.__aexit__(None, None, None)
        self._contexts.clear()
        self._sessions.clear()
