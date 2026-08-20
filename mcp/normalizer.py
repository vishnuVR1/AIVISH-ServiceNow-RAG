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
        if server_name == "servicenow":
            kind = "servicenow_incident" if "incident" in tool_name else "servicenow_problem" if "problem" in tool_name else "servicenow_change" if "change" in tool_name else "servicenow_record"
        elif server_name == "aem":
            kind = "aem_content_fragment" if "fragment" in tool_name else "aem_asset" if "asset" in tool_name else "aem_page"
        elif server_name == "ado":
            kind = "ado_work_item" if "work_item" in tool_name else "ado_build" if "build" in tool_name else "ado_release" if "release" in tool_name else "ado_record"
        else:
            kind = "mcp_record"
        normalized.append({
            "source_type": kind,
            "source_system": server_name,
            "record_id": str(current_id) if current_id is not None else None,
            "title": str(item.get("short_description") or item.get("title") or item.get("name") or current_id or tool_name),
            "content": _text(item.get("content") or item.get("description") or item),
            "status": item.get("state") or item.get("status"),
            "priority": item.get("priority"),
            "opened_at": item.get("opened_at") or item.get("created_at"),
            "updated_at": item.get("sys_updated_on") or item.get("updated_at"),
            "source_url": item.get("url") or item.get("link"),
            "evidence_level": "current_record",
            "raw": item,
        })
    return normalized
