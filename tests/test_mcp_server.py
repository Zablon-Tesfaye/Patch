"""MCP adapter tests: the tools must inspect data without modifying source files."""
from __future__ import annotations

from uuid import uuid4

import pytest

import mcp_server
from shared.db import init_db, insert_finding, insert_proposal
from shared.schema import (
    BreakingChangeRisk, Category, Finding, FixProposal, FixStrategy,
    SearchReplacePatch, Severity,
)


@pytest.fixture
def example_store(tmp_path, monkeypatch):
    demo = tmp_path / "demo-repo"
    demo.mkdir()
    (demo / "safe.py").write_text("query = unsafe_input\n", encoding="utf-8")
    db = tmp_path / "patch.db"
    finding = Finding(
        finding_id=uuid4(), severity=Severity.HIGH, category=Category.SQL_INJECTION,
        file="demo-repo/safe.py", line_start=1, line_end=1,
        vulnerable_code="query = unsafe_input",
        description="Unsafe query construction", exploit_path="Untrusted input to query",
        cwe="CWE-89", confidence=0.9,
    )
    proposal = FixProposal(
        proposal_id=uuid4(), finding_id=finding.finding_id,
        strategy=FixStrategy.PARAMETERIZE_QUERY, rank=1, title="Parameterize",
        rationale="Use safe placeholders", tradeoffs="Changes query arguments",
        breaking_change_risk=BreakingChangeRisk.LOW,
        patches=[SearchReplacePatch(
            file="demo-repo/safe.py", search="query = unsafe_input",
            replace="query = parameterized_input",
        )],
    )
    conn = init_db(db)
    insert_finding(conn, finding)
    insert_proposal(conn, proposal)
    conn.close()
    monkeypatch.setenv("PATCH_MCP_DB", str(db))
    monkeypatch.setattr(mcp_server, "DEMO_ROOT", demo)
    return finding, proposal, demo


def test_lists_findings_without_sensitive_source(example_store):
    finding, _, _ = example_store
    rows = mcp_server._finding_rows("high", 5)
    assert rows[0]["finding_id"] == str(finding.finding_id)
    assert "vulnerable_code" not in rows[0]
    with pytest.raises(ValueError):
        mcp_server._finding_rows("medium", 0)


def test_proposal_preflight_does_not_write(example_store):
    finding, proposal, demo = example_store
    options = mcp_server._proposals_for(str(finding.finding_id))
    assert options[0]["proposal_id"] == str(proposal.proposal_id)
    assert "patches" not in options[0]
    original = (demo / "safe.py").read_bytes()
    result = mcp_server._validate_proposal(str(proposal.proposal_id))
    assert result["valid"] is True
    assert result["files"][0]["fingerprint"]
    assert (demo / "safe.py").read_bytes() == original


def test_preflight_rejects_path_escape(example_store):
    _, proposal, demo = example_store
    outside = demo.parent / "outside.py"
    outside.write_text("query = unsafe_input", encoding="utf-8")
    # A manipulated stored proposal must not allow reads beyond the demo root.
    from shared.db import init_db
    import json
    conn = init_db(mcp_server._db_path())
    conn.execute(
        "UPDATE fix_proposals SET patches_json=? WHERE proposal_id=?",
        (json.dumps([{"file": "../outside.py",
                      "search": "query = unsafe_input", "replace": "fixed"}]),
         str(proposal.proposal_id)),
    )
    conn.commit()
    conn.close()
    with pytest.raises(ValueError):
        mcp_server._validate_proposal(str(proposal.proposal_id))


def test_missing_db_fails_closed(tmp_path, monkeypatch):
    monkeypatch.setenv("PATCH_MCP_DB", str(tmp_path / "missing.db"))
    with pytest.raises(FileNotFoundError):
        mcp_server._finding_rows(None, 5)
