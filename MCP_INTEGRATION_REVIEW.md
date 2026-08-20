# MCP Integration Review

The repository now contains a read-only MCP integration layer. MCP is disabled by default in `config/mcp_servers.yaml`; configure a real ServiceNow MCP endpoint and verify its actual tool names and argument schemas before enabling it.

## Runtime behavior

- Local FAISS retrieval remains available.
- Exact `INC`, `PRB`, and `CHG` identifiers are routed to ServiceNow MCP.
- MCP results are normalized to AIVISH evidence records.
- Unknown or write-capable tools are rejected by the permission allowlist.
- MCP failures are returned as structured errors rather than crashing the application.

## Main application integration

`main.py` still needs a repository-specific merge because its current retrieval and prompt functions must be connected to `MCPRouter.retrieve()`. The MCP package is isolated and ready for that merge. Do not enable the server until the actual MCP server contract is confirmed.

## Environment variables

```bash
export SERVICENOW_MCP_URL="https://your-mcp-endpoint.example/mcp"
export SERVICENOW_MCP_TOKEN="replace-me"
```

Install with:

```bash
pip install -r requirements.txt
```
