"""OpenAPI 기준선(contracts/openapi/v1.json)의 호환성 파괴 변경을 구조 비교로 찾는다 (P5).

기준선은 같은 커밋에서 손으로 고쳐 맞출 수 있어 `check_openapi_compat` 만으로는 삭제·타입 변경이 승인 없이 통과한다.
여기서는 base→head 기준선 diff 만 본다. 추가(경로·property·enum 값·컴포넌트)는 통과, 아래는 파괴 변경이다:
경로·메서드·컴포넌트·property 삭제, type/format/$ref/anyOf 모양 변경, 기존 property 의 옵션→필수, enum 값 삭제, 기존 파라미터 삭제·필수화, 새 필수 파라미터·필수 requestBody 추가, requestBody·응답 코드·응답 content/schema 삭제,
옵션→필수는 old 에 required 키가 없던 경우와 requestBody.required false→true 도 포함한다.
범위 밖: 제약 강화(maxLength·minimum·pattern 등), 기준 파일 삭제·이름 변경은 가드(architecture_guard)가 별도로 막는다.
title·description·default·example 변경은 무시한다.
주의: anyOf/oneOf/allOf 는 안쪽 제약(minimum 등)까지 통째로 비교하므로 그 안의 제약 변경도 '모양 변경'으로 잡힌다(veto 방향이라 허용).
"""
from __future__ import annotations

import json
from typing import Any

BASELINE_PATH = "contracts/openapi/v1.json"
_IGNORED = {"title", "description", "default", "example", "examples"}
_SHAPE_KEYS = {"type", "format", "$ref", "anyOf", "oneOf", "allOf", "items", "requestBody", "responses", "content", "schema"}
_METHODS = {"get", "put", "post", "delete", "options", "head", "patch", "trace"}


def _strip(node: Any) -> Any:
    if isinstance(node, dict):
        return {k: _strip(v) for k, v in node.items() if k not in _IGNORED}
    if isinstance(node, list):
        return [_strip(v) for v in node]
    return node


def _params(items: Any) -> dict[tuple[str, str], dict]:
    return {(str(p.get("in")), str(p.get("name"))): p for p in items or [] if isinstance(p, dict)}


def _walk(old: Any, new: Any, where: str, out: list[str]) -> None:
    if isinstance(old, dict) and isinstance(new, dict):
        for key, old_val in old.items():
            here = f"{where}::{key}"
            in_responses = where.endswith(("::responses", "::content"))
            if key in _IGNORED and not in_responses:
                continue
            if key not in new:
                if key in {"properties", "enum"}:
                    out.append(f"{where} {key} 삭제")
                elif key in _SHAPE_KEYS or in_responses:
                    out.append(f"{where} 삭제: {key}")
                continue
            new_val = new[key]
            if key == "properties" and isinstance(old_val, dict) and isinstance(new_val, dict):
                for name, prop in old_val.items():
                    if name not in new_val:
                        out.append(f"{where} property 삭제: {name}")
                    else:
                        _walk(prop, new_val[name], f"{where}.properties.{name}", out)
            elif key == "required" and isinstance(old_val, list) and isinstance(new_val, list):
                existed = set(old.get("properties") or {})
                for name in sorted((set(new_val) - set(old_val)) & existed):
                    out.append(f"{where} 옵션→필수: {name}")
            elif key == "required" and isinstance(old_val, bool):
                if new_val is True and not old_val:
                    out.append(f"{where} 옵션→필수(required=true)")
            elif key == "enum" and isinstance(old_val, list) and isinstance(new_val, list):
                removed = [v for v in old_val if v not in new_val]
                if removed:
                    out.append(f"{where} enum 값 삭제: {removed}")
            elif key == "parameters" and isinstance(old_val, list) and isinstance(new_val, list):
                old_p, new_p = _params(old_val), _params(new_val)
                for pk, param in old_p.items():
                    if pk not in new_p:
                        out.append(f"{where} 파라미터 삭제: {pk[1]}")
                    elif new_p[pk].get("required") and not param.get("required"):
                        out.append(f"{where} 파라미터 옵션→필수: {pk[1]}")
                    else:
                        _walk(param.get("schema"), new_p[pk].get("schema"), f"{where}::param.{pk[1]}", out)
                for pk, param in new_p.items():
                    if pk not in old_p and param.get("required"):
                        out.append(f"{where} 필수 파라미터 추가: {pk[1]}")
            elif key in {"type", "format", "$ref"}:
                if old_val != new_val:
                    out.append(f"{where} {key} 변경: {old_val} → {new_val}")
            elif key in {"anyOf", "oneOf", "allOf"}:
                if _strip(old_val) != _strip(new_val):
                    out.append(f"{where} {key} 모양 변경")
            elif isinstance(old_val, (dict, list)):
                _walk(old_val, new_val, here, out)
        # old 에 required 키가 아예 없던 경우(기본값 = 옵션)도 옵션→필수로 본다.
        if "required" not in old and "required" in new:
            nv = new["required"]
            if isinstance(nv, list):
                for name in sorted(set(nv) & set(old.get("properties") or {})):
                    out.append(f"{where} 옵션→필수: {name}")
            elif nv is True and "content" in old:
                out.append(f"{where} 옵션→필수(required=true)")
        if "requestBody" not in old and isinstance(new.get("requestBody"), dict) and new["requestBody"].get("required"):
            out.append(f"{where} 필수 requestBody 추가")
    elif isinstance(old, list) and isinstance(new, list) and len(old) == len(new):
        for i, (a, b) in enumerate(zip(old, new)):
            _walk(a, b, f"{where}[{i}]", out)
    elif isinstance(old, (dict, list)) and type(old) is not type(new):
        out.append(f"{where} 구조 변경")


def breaking_changes(base_text: str | None, head_text: str | None) -> list[str]:
    """base→head 기준선의 파괴 변경 목록. 읽을 수 없으면(파싱 실패) 보수적으로 한 건을 돌려준다."""
    if not base_text:
        return []
    try:
        base, head = json.loads(base_text), json.loads(head_text or "")
    except ValueError:
        return ["기준선 JSON 을 읽을 수 없음(구조 비교 불가)"]
    out: list[str] = []
    for path, methods in (base.get("paths") or {}).items():
        new_methods = (head.get("paths") or {}).get(path)
        if new_methods is None:
            out.append(f"경로 삭제: {path}")
            continue
        for method, op in methods.items():
            if method not in new_methods:
                if method in _METHODS:
                    out.append(f"메서드 삭제: {method.upper()} {path}")
            else:
                _walk(op, new_methods[method], f"{method.upper()} {path}", out)
    old_schemas = (base.get("components") or {}).get("schemas") or {}
    new_schemas = (head.get("components") or {}).get("schemas") or {}
    for name, schema in old_schemas.items():
        if name not in new_schemas:
            out.append(f"컴포넌트 삭제: {name}")
        else:
            _walk(schema, new_schemas[name], f"schema {name}", out)
    return out
