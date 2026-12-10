"""Read-only MCP tools on top of PATCH's existing SQLite review workflow.

Runs locally over stdio. No scan side effects, commits, token issuance, or
approval operations are exposed to a model or MCP client.
"""
from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from uuid import UUID

from mcp.server import MCPServer

from shared.db import list_findings, list_proposals_for_finding
from shared.patch_fingerprint import patch_digest
from shared.patch_validation import preview_replace, safe_target
from shared.paths import validate_remote_path
from shared.redaction import redact

mcp = MCPServer("patch-security")
ROOT = Path(__file__).resolve().parent
DEMO_ROOT = ROOT / "demo-repo"


def _db_path() -> Path:
    # Never initialize the database from MCP: inspection must be read-only.
    return Path(os.environ.get("PATCH_MCP_DB", str(ROOT / "patch.db"))).expanduser().resolve()


def _connect() -> sqlite3.Connection:
    path = _db_path()
    if not path.is_file():
        raise FileNotFoundError("PATCH findings database not found; run the scanner first")
    return sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)


def _finding_rows(severity: str | None, limit: int) -> list[dict]:
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ValueError("limit must be between 1 and 50")
    if severity is not None and severity not in {"critical", "high", "medium", "low"}:
        raise ValueError("unsupported severity filter")
    with _connect() as connection:
        findings = list_findings(connection)
    output = []
    for finding in findings:
        if severity and finding.severity.value != severity:
            continue
        output.append({
            "finding_id": str(finding.finding_id),
            "severity": finding.severity.value,
            "category": finding.category.value,
            "file": finding.file,
            "line_start": finding.line_start,
            "line_end": finding.line_end,
            "description": redact(finding.description[:700]),
            "cwe": finding.cwe,
            "confidence": finding.confidence,
        })
    order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    output.sort(key=lambda f: (order[f["severity"]], f["file"], f["line_start"]))
    return output[:limit]


def _proposals_for(finding_id: str) -> list[dict]:
    identifier = UUID(finding_id)
    with _connect() as connection:
        proposals = list_proposals_for_finding(connection, identifier)
    return [{
        "proposal_id": str(p.proposal_id),
        "rank": p.rank,
        "strategy": p.strategy.value,
        "title": p.title,
        "rationale": redact(p.rationale[:1000]),
        "tradeoffs": redact(p.tradeoffs[:1000]),
        "breaking_change_risk": p.breaking_change_risk.value,
        "patch_count": len(p.patches),
    } for p in proposals]


def _validate_proposal(proposal_id: str) -> dict:
    identifier = UUID(proposal_id)
    # Proposals are loaded by ID from the store, never accepted as model-supplied patches.
    with _connect() as connection:
        row = connection.execute(
            "SELECT finding_id FROM fix_proposals WHERE proposal_id = ?",
            (str(identifier),),
        ).fetchone()
        if row is None:
            raise ValueError("proposal not found")
        proposals = list_proposals_for_finding(connection, UUID(row[0]))
    proposal = next((p for p in proposals if p.proposal_id == identifier), None)
    if proposal is None:
        raise ValueError("proposal not found")

    checks = []
    for patch in proposal.patches:
        path = patch.file
        prefix = DEMO_ROOT.name + "/"
        if path.startswith(prefix):
            path = path[len(prefix):]
        # Both path validators and symlink resolution keep reads inside demo-repo.
        validate_remote_path(path)
        source_file = safe_target(DEMO_ROOT, path)
        original = source_file.read_text(encoding="utf-8")
        preview_replace(original, patch.search, patch.replace)
        checks.append({
            "file": patch.file,
            "valid": True,
            "fingerprint": patch_digest(patch.file, patch.search, patch.replace),
        })
    return {"proposal_id": proposal_id, "valid": True, "files": checks,
            "note": "Preview only; no file changes or approvals performed"}


@mcp.tool()
def list_security_findings(severity: str | None = None, limit: int = 20) -> list[dict]:
    """List stored first-party security findings (never secret code excerpts)."""
    return _finding_rows(severity, limit)


@mcp.tool()
def get_fix_options(finding_id: str) -> list[dict]:
    """Get ranked proposals for an existing finding without patch source text."""
    return _proposals_for(finding_id)


@mcp.tool()
def validate_fix_preview(proposal_id: str) -> dict:
    """Check stored patch preconditions against the local demo only; never write."""
    return _validate_proposal(proposal_id)


if __name__ == "__main__":
    mcp.run()
