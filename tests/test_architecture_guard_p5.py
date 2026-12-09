"""P5 계약 변경 승인: veto 는 `--p5-approved` + ADR `P5-APPROVAL:` 마커가 둘 다 있을 때만 flag 로 내려간다."""

from __future__ import annotations

import subprocess
from pathlib import Path

import architecture_guard as ag

CONTRACT = "src/api/schemas/x.py"
BASE_TEXT = "class Req:\n    a: str\n    b: int = 1\n"
REMOVED_TEXT = "class Req:\n    a: str\n"


def _sh(cwd: Path, *args: str) -> None:
    subprocess.run(args, cwd=cwd, check=True, capture_output=True)


def _repo(tmp_path: Path, *, adr_text: str | None) -> Path:
    _sh(tmp_path, "git", "init", "-q")
    _sh(tmp_path, "git", "config", "user.email", "t@example.invalid")
    _sh(tmp_path, "git", "config", "user.name", "t")
    (tmp_path / "src/api/schemas").mkdir(parents=True)
    (tmp_path / CONTRACT).write_text(BASE_TEXT, encoding="utf-8")
    _sh(tmp_path, "git", "add", "-A")
    _sh(tmp_path, "git", "commit", "-qm", "base")
    (tmp_path / CONTRACT).write_text(REMOVED_TEXT, encoding="utf-8")
    if adr_text is not None:
        (tmp_path / "docs/design").mkdir(parents=True)
        (tmp_path / "docs/design/ADR-2026-12-09-T.md").write_text(adr_text, encoding="utf-8")
    _sh(tmp_path, "git", "add", "-A")
    _sh(tmp_path, "git", "commit", "-qm", "change")
    return tmp_path


def _rules(repo: Path, **kw: bool) -> list[tuple[str, str]]:
    rep = ag.check(repo, "HEAD~1", "HEAD", frozen_approved=False, **kw)
    return [(f.rule, f.severity) for f in rep.findings]


def test_removal_without_flag_or_adr_is_veto(tmp_path):
    repo = _repo(tmp_path, adr_text=None)
    assert _rules(repo) == [("P5.contract_field_removed", "veto")]


def test_flag_without_adr_is_still_veto(tmp_path):
    repo = _repo(tmp_path, adr_text=None)
    assert _rules(repo, p5_approved=True) == [("P5.contract_field_removed", "veto")]


def test_adr_without_flag_is_still_veto(tmp_path):
    repo = _repo(tmp_path, adr_text=f"P5-APPROVAL: {CONTRACT}\n")
    assert _rules(repo) == [("P5.contract_field_removed", "veto")]


def test_adr_naming_another_file_is_still_veto(tmp_path):
    repo = _repo(tmp_path, adr_text="P5-APPROVAL: src/api/schemas/other.py\n")
    assert _rules(repo, p5_approved=True) == [("P5.contract_field_removed", "veto")]


def test_indented_marker_does_not_approve(tmp_path):
    repo = _repo(tmp_path, adr_text=f"    P5-APPROVAL: {CONTRACT}\n")
    assert _rules(repo, p5_approved=True) == [("P5.contract_field_removed", "veto")]


def test_flag_and_adr_marker_downgrade_to_flag(tmp_path):
    repo = _repo(tmp_path, adr_text=f"P5-APPROVAL: {CONTRACT}\n")
    assert _rules(repo, p5_approved=True) == [("P5.contract_change_approved", "flag")]
