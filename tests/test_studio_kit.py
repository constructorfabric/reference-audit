"""The optional Constructor Studio kit: its manifest and skill stay in step with the package."""

from __future__ import annotations

import re
import tomllib
import typing
from pathlib import Path

import typer.main

from reference_audit import cli
from reference_audit.models import AlignmentFinding, AuditReport, EntryAudit, FieldFinding, Verdict

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = tomllib.loads((ROOT / ".cf-studio-kit.toml").read_text())
(KIT,) = MANIFEST["kits"]
SKILL = ROOT / "kit" / "skills" / "reference-audit" / "SKILL.md"


def test_manifest_shape():
    assert MANIFEST["manifest_version"] == "1.0"
    assert KIT["slug"] == "reference-audit"
    for resource in KIT["resources"]:
        assert (ROOT / resource["source"]).is_file(), resource["source"]


def test_kit_version_tracks_package_version():
    package = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]
    assert KIT["version"] == package


def test_skill_frontmatter_name():
    # `cf-<slug>` is published as-is by `cfs generate-agents` (no `cf-reference-audit-` prefix added).
    assert re.search(r"^name: cf-reference-audit$", SKILL.read_text(), re.M)


def test_skill_mentions_only_real_cli_options():
    audit = typer.main.get_command(cli.app).commands["audit"]
    known = {opt for param in audit.params for opt in param.opts} | {"--help"}
    mentioned = set(re.findall(r"(?<![\w-])--[a-z][a-z-]*", SKILL.read_text()))
    assert mentioned, "the skill names no options; did the regex break?"
    assert mentioned <= known, mentioned - known


def test_skill_mentions_only_real_report_fields():
    text = SKILL.read_text()
    for model, fields in [
        (AuditReport, ["entries", "cited_but_missing", "uncited", "unparsed", "notes", "summary"]),
        (EntryAudit, ["verdict", "unresolved_reasons", "issues", "field_findings",
                      "alignment_findings", "canonical_bibtex"]),
        (Verdict, ["kind", "artifacts", "contradiction_findings"]),
        (FieldFinding, ["status", "canonical_value"]),
        (AlignmentFinding, ["status", "evidence_quote"]),
    ]:
        for field in fields:
            assert field in model.model_fields, (model.__name__, field)
            assert re.search(rf"`[^`\n]*\b{field}\b[^`\n]*`", text), field
    for kind in typing.get_args(Verdict.model_fields["kind"].annotation):
        assert f'`kind: "{kind}"`' in text, kind
    for status in typing.get_args(AlignmentFinding.model_fields["status"].annotation):
        assert f"`{status}`" in text, status
