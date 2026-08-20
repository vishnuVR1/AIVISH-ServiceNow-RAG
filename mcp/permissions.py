from __future__ import annotations


class PermissionPolicy:
    """Read-only allowlist. Write tools are rejected by default."""

    def __init__(self, allowed_tools: dict[str, set[str]] | None = None):
        self.allowed_tools = allowed_tools or {}

    def is_allowed(self, server_name: str, tool_name: str) -> bool:
        return tool_name in self.allowed_tools.get(server_name, set())

    def assert_allowed(self, server_name: str, tool_name: str) -> None:
        if not self.is_allowed(server_name, tool_name):
            raise PermissionError(
                f"MCP tool '{tool_name}' is not allowed for server '{server_name}'"
            )
