# PATCH MCP tools

PATCH exposes a **read-only local MCP server** using the official Python SDK and the application's existing SQLite data and preflight functions.

## Start

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python mcp_server.py
```

The stdio MCP server is intended to be launched by a trusted local MCP client. Do not publish it as an unauthenticated network service. Set `PATCH_MCP_DB=/absolute/path/to/patch.db` if your findings database has a different location. The DB must already exist: the MCP server never seeds fixtures or initializes findings.

## Tools

- `list_security_findings(severity, limit)`: list stored findings by severity without source snippets.
- `get_fix_options(finding_id)`: get ranked, stored proposals without patch replacement text.
- `validate_fix_preview(proposal_id)`: validate the stored proposal's search/replace preconditions against local `demo-repo`, returning patch fingerprints. **This never writes files.**

Validation applies the existing safe-target, repository path and deterministic replacement checks. The server does **not** expose scanner execution, GitHub commits, approvals, policy bypasses, pull requests, or arbitrary repository paths.

All findings and proposals come from the existing DB; live model inference remains in the existing detection and proposal workflow. Only run the server with a trusted local host that is authorized to inspect this demo database.

## Tests

```bash
pytest -q tests/test_mcp_server.py
```

The test suite uses temporary SQLite and source fixtures and checks for read-only behavior and rejected path escapes. The MCP protocol transport and deployment to a production host are not covered by these unit tests.
