from __future__ import annotations

import base64
from typing import Any
from urllib.parse import urlparse

import requests


class ADOClient:
    """Read-only Azure DevOps REST client authenticated with a PAT."""

    def __init__(self, organization_url: str, pat: str, project: str, timeout: float = 30.0):
        if not organization_url or not pat or not project:
            raise ValueError("AZDO_ORG_URL, AZDO_PAT, and AZDO_PROJECT are required")
        self.organization_url = organization_url.rstrip("/")
        self.project = project
        self.timeout = timeout
        self.api_url = f"{self.organization_url}/{project}"
        self.release_api_url = self._release_api_url()
        encoded_credentials = base64.b64encode(f":{pat}".encode("ascii")).decode("ascii")
        self.headers = {
            "Authorization": f"Basic {encoded_credentials}",
            "Accept": "application/json",
        }

    def _release_api_url(self) -> str:
        parsed = urlparse(self.organization_url)
        host = parsed.netloc
        if host.endswith(".visualstudio.com"):
            organization = host.split(".", 1)[0]
            return f"{parsed.scheme}://vsrm.dev.azure.com/{organization}/{self.project}"
        return self.api_url

    def _request(self, method: str, url: str, **kwargs: Any) -> dict[str, Any]:
        response = requests.request(
            method,
            url,
            headers=self.headers,
            timeout=self.timeout,
            **kwargs,
        )
        response.raise_for_status()
        return response.json()

    @staticmethod
    def _escape_wiql(value: str) -> str:
        return value.replace("'", "''")

    def search_work_items(self, query: str) -> list[dict[str, Any]]:
        term = self._escape_wiql(query.strip()[:200])
        wiql = {
            "query": (
                "SELECT [System.Id], [System.Title], [System.State], "
                "[System.WorkItemType], [System.Description], [System.AssignedTo], "
                "[System.CreatedDate], [System.ChangedDate] "
                "FROM WorkItems WHERE [System.TeamProject] = @project "
                f"AND (CONTAINS([System.Title], '{term}') "
                f"OR CONTAINS([System.Description], '{term}')) "
                "ORDER BY [System.ChangedDate] DESC"
            )
        }
        result = self._request(
            "POST",
            f"{self.api_url}/_apis/wit/wiql?api-version=7.1",
            json=wiql,
        )
        ids = [item["id"] for item in result.get("workItems", [])[:50]]
        return self._get_work_items(ids)

    def get_work_item(self, item_id: int) -> list[dict[str, Any]]:
        return self._get_work_items([item_id])

    def _get_work_items(self, ids: list[int]) -> list[dict[str, Any]]:
        if not ids:
            return []
        result = self._request(
            "GET",
            f"{self.api_url}/_apis/wit/workitems",
            params={"ids": ",".join(str(item_id) for item_id in ids), "api-version": "7.1"},
        )
        records = []
        for item in result.get("value", []):
            fields = item.get("fields", {})
            records.append({
                "id": item.get("id"),
                "title": fields.get("System.Title"),
                "description": fields.get("System.Description"),
                "state": fields.get("System.State"),
                "work_item_type": fields.get("System.WorkItemType"),
                "assigned_to": (fields.get("System.AssignedTo") or {}).get("displayName"),
                "created_at": fields.get("System.CreatedDate"),
                "updated_at": fields.get("System.ChangedDate"),
                "url": item.get("url"),
            })
        return records

    def search_builds(self, query: str) -> list[dict[str, Any]]:
        result = self._request(
            "GET",
            f"{self.api_url}/_apis/build/builds",
            params={"$top": 50, "queryOrder": "finishTimeDescending", "api-version": "7.1"},
        )
        term = query.casefold()
        records = []
        for item in result.get("value", []):
            searchable = f"{item.get('buildNumber', '')} {item.get('definition', {}).get('name', '')}"
            if not term or term in searchable.casefold():
                records.append(self._build_record(item))
        return records

    def search_releases(self, query: str) -> list[dict[str, Any]]:
        result = self._request(
            "GET",
            f"{self.release_api_url}/_apis/release/releases",
            params={"$top": 50, "queryOrder": "descending", "api-version": "7.1"},
        )
        term = query.casefold()
        return [
            self._release_record(item)
            for item in result.get("value", [])
            if not term or term in f"{item.get('name', '')} {item.get('releaseDefinition', {}).get('name', '')}".casefold()
        ]

    @staticmethod
    def _build_record(item: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": item.get("id"),
            "title": item.get("buildNumber") or item.get("definition", {}).get("name"),
            "description": item.get("definition", {}).get("name"),
            "state": item.get("status") or item.get("result"),
            "created_at": item.get("startTime"),
            "updated_at": item.get("finishTime"),
            "url": item.get("_links", {}).get("web", {}).get("href"),
        }

    @staticmethod
    def _release_record(item: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": item.get("id"),
            "title": item.get("name") or item.get("releaseDefinition", {}).get("name"),
            "description": item.get("releaseDefinition", {}).get("name"),
            "state": item.get("status"),
            "created_at": item.get("createdOn"),
            "updated_at": item.get("modifiedOn"),
            "url": item.get("_links", {}).get("web", {}).get("href"),
        }

    def retrieve(self, tool: str, arguments: dict[str, Any]) -> list[dict[str, Any]]:
        if tool == "get_work_item":
            return self.get_work_item(int(arguments["id"]))
        if tool == "search_work_items":
            return self.search_work_items(str(arguments.get("query", "")))
        if tool == "search_builds":
            return self.search_builds(str(arguments.get("query", "")))
        if tool == "search_releases":
            return self.search_releases(str(arguments.get("query", "")))
        raise ValueError(f"Unsupported ADO operation: {tool}")
