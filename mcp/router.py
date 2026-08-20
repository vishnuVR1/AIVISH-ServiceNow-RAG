from __future__ import annotations

import re
from typing import Any

from .client_manager import MCPClientManager
from .normalizer import normalize_mcp_result

_INCIDENT_RE = re.compile(r"\bINC\d{5,}\b", re.IGNORECASE)
_PROBLEM_RE = re.compile(r"\bPRB\d{5,}\b", re.IGNORECASE)
_CHANGE_RE = re.compile(r"\bCHG\d{5,}\b", re.IGNORECASE)
_WORK_ITEM_RE = re.compile(r"\b(?:work item|wi)\s*#?([0-9]+)\b", re.IGNORECASE)


class MCPRouter:
    def __init__(self, manager: MCPClientManager):
        self.manager = manager

    def classify(self, question: str) -> tuple[str, str, dict[str, Any]] | None:
        text = question.strip()
        lower = text.lower()
        match = _INCIDENT_RE.search(text)
        if match:
            return "servicenow", "get_incident", {"number": match.group(0).upper()}
        match = _PROBLEM_RE.search(text)
        if match:
            return "servicenow", "get_problem", {"number": match.group(0).upper()}
        match = _CHANGE_RE.search(text)
        if match:
            return "servicenow", "get_change", {"number": match.group(0).upper()}
        match = _WORK_ITEM_RE.search(text)
        if match and ("azure devops" in lower or "ado" in lower or "work item" in lower):
            return "ado", "get_work_item", {"id": int(match.group(1))}
        if any(term in lower for term in ("content fragment", "aem page", "aem asset", "aem site", "aem experience")):
            if "content fragment" in lower:
                return "aem", "search_content_fragments", {"query": text}
            if "asset" in lower:
                return "aem", "search_assets", {"query": text}
            return "aem", "search_pages", {"query": text}
        if any(term in lower for term in ("azure devops", "ado", "pipeline", "build", "release", "sprint", "work item")):
            if "build" in lower or "pipeline" in lower:
                return "ado", "search_builds", {"query": text}
            if "release" in lower:
                return "ado", "search_releases", {"query": text}
            return "ado", "search_work_items", {"query": text}
        if any(term in lower for term in ("incident", "servicenow", "service now", "problem record", "change record")):
            return "servicenow", "search_incidents", {"query": text}
        return None

    async def retrieve(self, question: str) -> dict[str, Any]:
        route = self.classify(question)
        if not route:
            return {"evidence": [], "route": None, "error": None}
        server, tool, arguments = route
        try:
            result = await self.manager.call_tool(server, tool, arguments)
            return {"evidence": normalize_mcp_result(server, tool, result, str(arguments.get("number") or arguments.get("id") or "")), "route": {"server": server, "tool": tool}, "error": None}
        except Exception as exc:
            return {"evidence": [], "route": {"server": server, "tool": tool}, "error": f"MCP retrieval unavailable: {exc}"}
