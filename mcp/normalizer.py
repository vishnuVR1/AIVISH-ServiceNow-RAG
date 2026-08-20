from __future__ import annotations

import json
from typing import Any


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    return json.dumps(value, ensure_ascii=False, default=str)


def normalize_mcp_result(server_name: str, tool_name: str, result: Any, record_id: str | None = None) -> list[dict[str, Any]]:
    if isinstance(result, dict):
        items = result.get("records") or result.get("results") or result.get("data")
        items = items if isinstance(items, list) else [result]
    elif isinstance(result, list):
        items = result
    else:
        items = [{"content": _text(result)}]

    normalized = []
    for item in items:
        if not isinstance(item, dict):
            item = {"content": _text(item)}
        current_id = item.get("sys_id") or item.get("number") or item.get("id") or record_id
        number = str(current_id) if current_id is not None else None
        if tool_name.endswith("incident") or tool_name.endswith("incidents"):
            kind = "servicenow_incident"
        elif tool_name.endswith("problem") or tool_name.endswith("problems"):
            kind = "servicenow_problem"
        elif tool_name.endswith("change") or tool_name.endswith("changes"):
            kind = "servicenow_change"
        else:
            kind = "mcp_record"
        normalized.append({
            "source_type": kind,
            "source_system": server_name,
            "record_id": number,
            "title": str(item.get("short_description") or item.get("title") or number or tool_name),
            "content": _text(item.get("content") or item.get("description") or item),
            "status": item.get("state") or item.get("status"),
            "priority": item.get("priority"),
            "opened_at": item.get("opened_at") or item.get("openedAt"),
            "updated_at": item.get("sys_updated_on") or item.get("updated_at"),
            "source_url": item.get("url") or item.get("link"),
            "evidence_level": "current_record",
            "raw": item,
        })
    return normalized
