"""OpenAPI 기준선의 파괴 변경은 P5 마커+플래그 없이는 veto, 추가는 통과."""

from __future__ import annotations

import copy
import json
import subprocess
from pathlib import Path

import architecture_guard as ag
import openapi_baseline as ob
import pytest

# 모듈 기본값(경고 모드)을 fixture 가 덮기 전에 읽어 둔다.
_DEFAULT_BLOCKING = ag.BASELINE_BLOCKING

BASELINE = "contracts/openapi/v1.json"
DOC = {
    "paths": {
        "/a": {
            "post": {
                "parameters": [{"in": "query", "name": "q", "required": False, "schema": {"type": "string"}}],
                "requestBody": {"required": False, "content": {"application/json": {"schema": {"$ref": "#/components/schemas/Req"}}}},
                "responses": {
                    "200": {"content": {"application/json": {"schema": {"$ref": "#/components/schemas/Req"}}}},
                    "404": {"description": "nf"},
                },
            },
            "get": {},
        },
        "/b": {"get": {}},
    },
    "components": {
        "schemas": {
            "Req": {
                "type": "object",
                "required": ["a"],
                "properties": {
                    "a": {"type": "string", "title": "A"},
                    "b": {"type": "integer", "default": 1},
                    "kind": {"type": "string", "enum": ["x", "y"]},
                },
            },
            "Gone": {"type": "object", "properties": {}},
            "Loose": {"type": "object", "properties": {"x": {"type": "string"}}},
        }
    },
}


def _edit(fn):
    doc = copy.deepcopy(DOC)
    fn(doc)
    return json.dumps(doc)


def _changes(fn):
    return ob.breaking_changes(json.dumps(DOC), _edit(fn))


def test_additions_and_description_changes_pass():
    def add(d):
        d["paths"]["/c"] = {"get": {}}
        d["components"]["schemas"]["Req"]["properties"]["c"] = {"type": "string"}
        d["components"]["schemas"]["Req"]["properties"]["kind"]["enum"].append("z")
        d["components"]["schemas"]["Req"]["properties"]["a"]["title"] = "renamed"
        d["components"]["schemas"]["Req"]["properties"]["b"]["default"] = 2
        d["components"]["schemas"]["New"] = {"type": "object"}
        d["paths"]["/a"]["post"]["responses"]["409"] = {"description": "new code"}
        d["paths"]["/a"]["post"]["parameters"].append(
            {"in": "query", "name": "opt", "required": False, "schema": {"type": "string"}})
        d["components"]["schemas"]["Req"]["required"].append("c")  # 새 property 의 필수는 MINOR

    assert _changes(add) == []


def test_each_breaking_change_is_found():
    cases = {
        "property": lambda d: d["components"]["schemas"]["Req"]["properties"].pop("b"),
        "type": lambda d: d["components"]["schemas"]["Req"]["properties"]["b"].update(type="string"),
        "required": lambda d: d["components"]["schemas"]["Req"]["required"].append("b"),
        "enum": lambda d: d["components"]["schemas"]["Req"]["properties"]["kind"]["enum"].remove("y"),
        "path": lambda d: d["paths"].pop("/b"),
        "method": lambda d: d["paths"]["/a"].pop("get"),
        "component": lambda d: d["components"]["schemas"].pop("Gone"),
        "param": lambda d: d["paths"]["/a"]["post"].update(parameters=[]),
        "param_required": lambda d: d["paths"]["/a"]["post"]["parameters"][0].update(required=True),
        "required_key_absent_in_old": lambda d: d["components"]["schemas"]["Loose"].update(required=["x"]),
        "request_body_required": lambda d: d["paths"]["/a"]["post"]["requestBody"].update(required=True),
        "new_required_query_param": lambda d: d["paths"]["/a"]["post"]["parameters"].append(
            {"in": "query", "name": "must", "required": True, "schema": {"type": "string"}}),
        "response_code_removed": lambda d: d["paths"]["/a"]["post"]["responses"].pop("404"),
        "response_content_removed": lambda d: d["paths"]["/a"]["post"]["responses"]["200"].pop("content"),
        "response_schema_removed": lambda d: d["paths"]["/a"]["post"]["responses"]["200"]["content"]["application/json"].pop("schema"),
        "request_body_removed": lambda d: d["paths"]["/a"]["post"].pop("requestBody"),
        "new_required_request_body": lambda d: d["paths"]["/b"]["get"].update(requestBody={"required": True, "content": {}}),
    }
    for name, fn in cases.items():
        assert _changes(fn), name


def test_unreadable_head_is_conservative():
    assert ob.breaking_changes(json.dumps(DOC), "{not json")


@pytest.fixture(autouse=True)
def _blocking(monkeypatch):
    """아래 시험들은 차단 모드의 판정을 고정한다. 경고 모드 시험은 안에서 False 로 되돌린다."""
    monkeypatch.setattr(ag, "BASELINE_BLOCKING", True)


def _sh(cwd: Path, *args: str) -> None:
    subprocess.run(args, cwd=cwd, check=True, capture_output=True)


def _repo(tmp_path: Path, head_doc: str, *, adr_text: str | None = None) -> Path:
    _sh(tmp_path, "git", "init", "-q")
    _sh(tmp_path, "git", "config", "user.email", "t@example.invalid")
    _sh(tmp_path, "git", "config", "user.name", "t")
    (tmp_path / "contracts/openapi").mkdir(parents=True)
    (tmp_path / BASELINE).write_text(json.dumps(DOC), encoding="utf-8")
    _sh(tmp_path, "git", "add", "-A")
    _sh(tmp_path, "git", "commit", "-qm", "base")
    (tmp_path / BASELINE).write_text(head_doc, encoding="utf-8")
    if adr_text is not None:
        (tmp_path / "docs/design").mkdir(parents=True)
        (tmp_path / "docs/design/ADR-2026-12-09-T.md").write_text(adr_text, encoding="utf-8")
    _sh(tmp_path, "git", "add", "-A")
    _sh(tmp_path, "git", "commit", "-qm", "change")
    return tmp_path


def _rules(repo: Path, **kw: bool) -> list[tuple[str, str]]:
    rep = ag.check(repo, "HEAD~1", "HEAD", frozen_approved=False, **kw)
    return [(f.rule, f.severity) for f in rep.findings]


def _removed_b(d):
    d["components"]["schemas"]["Req"]["properties"].pop("b")


def test_additive_baseline_change_passes_guard(tmp_path):
    def add(d):
        d["paths"]["/c"] = {"get": {}}

    assert _rules(_repo(tmp_path, _edit(add))) == []


def test_breaking_baseline_change_is_veto_without_flag_and_marker(tmp_path):
    assert _rules(_repo(tmp_path, _edit(_removed_b))) == [("P5.openapi_baseline_changed", "veto")]


def test_flag_only_or_marker_only_or_other_file_marker_stay_veto(tmp_path_factory):
    head = _edit(_removed_b)
    flag_only = _repo(tmp_path_factory.mktemp("a"), head)
    assert _rules(flag_only, p5_approved=True) == [("P5.openapi_baseline_changed", "veto")]
    marker_only = _repo(tmp_path_factory.mktemp("b"), head, adr_text=f"P5-APPROVAL: {BASELINE}\n")
    assert _rules(marker_only) == [("P5.openapi_baseline_changed", "veto")]
    other = _repo(tmp_path_factory.mktemp("c"), head, adr_text="P5-APPROVAL: src/api/schemas/x.py\n")
    assert _rules(other, p5_approved=True) == [("P5.openapi_baseline_changed", "veto")]
    closed = _repo(tmp_path_factory.mktemp("d"), head, adr_text=f"P5-APPROVAL-CLOSED: {BASELINE}\n")
    assert _rules(closed, p5_approved=True) == [("P5.openapi_baseline_changed", "veto")]


def test_flag_and_marker_downgrade_to_flag(tmp_path):
    repo = _repo(tmp_path, _edit(_removed_b), adr_text=f"P5-APPROVAL: {BASELINE}\n")
    assert _rules(repo, p5_approved=True) == [("P5.contract_change_approved", "flag")]


def test_baseline_deleted_or_renamed_is_veto_and_approvable(tmp_path_factory):
    for kind in ("delete", "rename"):
        repo = _repo(tmp_path_factory.mktemp(kind), json.dumps(DOC), adr_text=f"P5-APPROVAL: {BASELINE}\n")
        # 위 커밋은 기준선을 그대로 둔다: 먼저 삭제/이름 변경을 별도 커밋으로 만든다.
        if kind == "delete":
            _sh(repo, "git", "rm", "-q", BASELINE)
        else:
            _sh(repo, "git", "mv", BASELINE, "contracts/openapi/v1.moved.json")
        _sh(repo, "git", "commit", "-qm", kind)
        assert _rules(repo) == [("P5.openapi_baseline_changed", "veto")], kind
        assert _rules(repo, p5_approved=True) == [("P5.contract_change_approved", "flag")], kind


def test_closed_marker_is_not_a_marker():
    assert ag._P5_APPROVAL_RE.findall(f"P5-APPROVAL-CLOSED: {BASELINE}\n") == []
    assert ag._P5_APPROVAL_RE.findall(f"P5-APPROVAL: {BASELINE}\n") == [BASELINE]


def test_baseline_deleted_or_renamed_with_flag_but_no_marker_stays_veto(tmp_path_factory):
    for kind in ("delete", "rename"):
        # ADR 은 있지만 P5-APPROVAL 마커가 없다 -> 플래그만으로는 허용되지 않는다.
        repo = _repo(tmp_path_factory.mktemp(kind), json.dumps(DOC), adr_text="no marker here")
        if kind == "delete":
            _sh(repo, "git", "rm", "-q", BASELINE)
        else:
            _sh(repo, "git", "mv", BASELINE, "contracts/openapi/v1.moved.json")
        _sh(repo, "git", "commit", "-qm", kind)
        assert _rules(repo, p5_approved=True) == [("P5.openapi_baseline_changed", "veto")], kind


def test_default_is_warn_only():
    assert _DEFAULT_BLOCKING is False


def test_warn_mode_reports_breaking_change_as_flag_without_veto(tmp_path, monkeypatch):
    monkeypatch.setattr(ag, "BASELINE_BLOCKING", False)
    repo = _repo(tmp_path, _edit(_removed_b))
    rep = ag.check(repo, "HEAD~1", "HEAD", frozen_approved=False)
    assert [(f.rule, f.severity) for f in rep.findings] == [("P5.openapi_baseline_changed", "flag")]
    assert not rep.vetoed and rep.flagged


def test_warn_mode_reports_deleted_baseline_as_flag(tmp_path, monkeypatch):
    monkeypatch.setattr(ag, "BASELINE_BLOCKING", False)
    repo = _repo(tmp_path, _edit(_removed_b))
    _sh(repo, "git", "rm", "-q", BASELINE)
    _sh(repo, "git", "commit", "-qm", "drop")
    assert _rules(repo) == [("P5.openapi_baseline_changed", "flag")]
