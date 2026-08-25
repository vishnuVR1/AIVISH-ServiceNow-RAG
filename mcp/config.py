from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


@dataclass(frozen=True)
class MCPServerConfig:
    name: str
    enabled: bool = False
    transport: str = "streamable_http"
    url: str | None = None
    token: str | None = None
    auth_type: str = "bearer"
    command: str | None = None
    args: tuple[str, ...] = ()
    timeout_seconds: float = 30.0
    allowed_tools: tuple[str, ...] = ()


@dataclass(frozen=True)
class MCPConfig:
    servers: dict[str, MCPServerConfig] = field(default_factory=dict)


def _env_value(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, str) and value.startswith("${") and value.endswith("}"):
        return os.getenv(value[2:-1])
    return str(value)


def _required_env(raw: dict[str, Any], key: str) -> str | None:
    env_name = raw.get(key)
    return os.getenv(env_name) if env_name else None


def load_mcp_config(path: str | Path = "config/mcp_servers.yaml") -> MCPConfig:
    config_path = Path(path)
    if not config_path.exists():
        return MCPConfig()
    with config_path.open("r", encoding="utf-8") as handle:
        document = yaml.safe_load(handle) or {}
    servers: dict[str, MCPServerConfig] = {}
    for name, raw in (document.get("servers") or {}).items():
        if not isinstance(raw, dict):
            raise ValueError(f"MCP server '{name}' must be a mapping")
        transport = str(raw.get("transport", "streamable_http")).lower()
        if transport not in {"streamable_http", "stdio"}:
            raise ValueError(f"Unsupported transport for '{name}': {transport}")
        auth_type = str(raw.get("auth_type", "bearer")).lower()
        if auth_type not in {"none", "bearer", "basic", "oauth"}:
            raise ValueError(f"Unsupported auth_type for '{name}': {auth_type}")
        timeout = float(raw.get("timeout_seconds", 30))
        if timeout <= 0:
            raise ValueError(f"timeout_seconds must be positive for '{name}'")
        servers[name] = MCPServerConfig(
            name=name,
            enabled=bool(raw.get("enabled", False)),
            transport=transport,
            url=_env_value(raw.get("url")) or _required_env(raw, "url_env"),
            token=_env_value(raw.get("token")) or _required_env(raw, "token_env"),
            auth_type=auth_type,
            command=raw.get("command"),
            args=tuple(str(item) for item in raw.get("args", [])),
            timeout_seconds=timeout,
            allowed_tools=tuple(str(item) for item in raw.get("allowed_tools", [])),
        )
    return MCPConfig(servers=servers)
