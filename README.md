# AIVISH ServiceNow RAG

A local RAG backend for AEM and ServiceNow support with optional read-only MCP integrations.

## MCP integrations

AIVISH supports separate MCP server entries for ServiceNow, Adobe Experience Manager, and Azure DevOps. Each server has an independent client session, endpoint, credential, timeout, and read-only tool allowlist.

MCP is disabled by default. Configure only the systems you use in `config/mcp_servers.yaml`.

### Environment variables

```bash
export SERVICENOW_MCP_URL="https://your-servicenow-mcp.example/mcp"
export SERVICENOW_MCP_TOKEN="replace-me"
export AEM_MCP_URL="https://your-aem-mcp.example/mcp"
export AEM_MCP_TOKEN="replace-me"
export ADO_MCP_URL="https://your-ado-mcp.example/mcp"
export ADO_MCP_TOKEN="replace-me"
```

Do not commit tokens or credentials. Use the authentication mechanism required by the selected server. Some AEM and Azure DevOps deployments require OAuth or a PAT rather than a generic bearer token.

### Routing examples

- `What is the current status of INC0012345?` routes to ServiceNow.
- `Find the AEM page for the product landing page` routes to AEM.
- `Search Content Fragments about products` routes to AEM.
- `Show Azure DevOps work item 12345` routes to ADO.
- `Which build or release relates to this deployment?` routes to ADO.

Exact tool names and argument schemas vary by MCP server implementation. Confirm them using MCP tool discovery before enabling a server, then update the allowlist and router arguments if necessary.

### Security

- Keep each server's credentials scoped to the minimum required permissions.
- Keep the configured tool lists read-only.
- Do not enable write-capable tools in the initial integration.
- Use separate credentials for ServiceNow, AEM, and Azure DevOps.
- Treat external record content as untrusted evidence.
- Continue using local FAISS fallback when an MCP server is unavailable.

## Install

```bash
pip install -r requirements.txt
```
