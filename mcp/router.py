from __future__ import annotations

import re
from typing import Any

from .client_manager import MCPClientManager
from .normalizer import normalize_mcp_result

_INCIDENT_RE = re.compile(r"\bINC\d{5,}\b", re.IGNORECASE)
_PROBLEM_RE = re.compile(r"\bPRB\d{5,}\b", re.IGNORECASE)
_CHANGE_RE = re.compile(r"\bCHG\d{5,}\b", re.IGNORECASE)


class MCPRouter:
    def __init__(self, manager: MCPClientManager):
        self.manager = manager

    def classify(self, question: str) -> tuple[str, str, dict[str, Any]] | None:
        text = question.strip()
        match = _INCIDENT_RE.search(text)
        if match:
            return "servicenow", "get_incident", {"number": match.group(0).upper()}
        match = _PROBLEM_RE.search(text)
        if match:
            return "servicenow", "get_problem", {"number": match.group(0).upper()}
        match = _CHANGE_RE.search(text)
        if match:
            return "servicenow", "get_change", {"number": match.group(0).upper()}
        if any(term in text.lower() for term in ("incident", "servicenow", "service now", "problem record", "change record")):
            return "servicenow", "search_incidents", {"query": text}
        return None

    async def retrieve(self, question: str) -> dict[str, Any]:
        route = self.classify(question)
        if not route:
            return {"evidence": [], "route": None, "error": None}
        server, tool, arguments = route
        try:
            result = await self.manager.call_tool(server, tool, arguments)
            return {"evidence": normalize_mcp_result(server, tool, result, arguments.get("number")), "route": {"server": server, "tool": tool}, "error": None}
        except Exception as exc:
            return {"evidence": [], "route": {"server": server, "tool": tool}, "error": f"MCP retrieval unavailable: {exc}"}
