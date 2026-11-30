"""Fixture tests for the route and MCP tool documentation checks."""
from __future__ import annotations

import sys

import pytest
from fastapi import FastAPI
from pydantic import BaseModel

from hygiene import check_mcp_docs, check_openapi
from hygiene.common import load_limits


class Item(BaseModel):
    name: str


@pytest.fixture
def limits() -> dict:
    data = load_limits()
    data["openapi"]["app_target"] = "fixture_app_mod:app"
    data["openapi"]["source_dirs"] = ["src"]
    data["mcp_docs"]["registry_target"] = "fixture_tools_mod:TOOLS"
    data["mcp_docs"]["source_dirs"] = ["src"]
    return data


@pytest.fixture(autouse=True)
def clean_modules():
    yield
    for name in ("fixture_app_mod", "fixture_tools_mod"):
        sys.modules.pop(name, None)


def write_module(root, name: str, body: str) -> None:
    (root / "src").mkdir(exist_ok=True)
    (root / "src" / f"{name}.py").write_text(body, encoding="utf-8")


def messages(findings) -> list[str]:
    return [f.message for f in findings]


def test_documented_routes_pass():
    app = FastAPI()

    def list_items():
        return []

    def delete_item(item_id: int):
        return None

    app.add_api_route("/items", list_items, methods=["GET"], summary="List items", response_model=list[Item])
    app.add_api_route("/items/{item_id}", delete_item, methods=["DELETE"], summary="Delete item", status_code=204)

    assert check_openapi.inspect_app(app, set()) == []


def test_route_without_summary_or_schema_fails():
    app = FastAPI()

    def bare():
        return {}

    app.add_api_route("/bare", bare, methods=["GET"])

    problems = [p for _, p in check_openapi.inspect_app(app, set())]
    assert problems == ["route has no summary", "route has no response schema"]


def test_ignored_paths_are_skipped():
    app = FastAPI()

    def health():
        return {}

    app.add_api_route("/health", health, methods=["GET"])

    assert check_openapi.inspect_app(app, {"/health"}) == []


def test_openapi_check_loads_app_from_module(tmp_path, limits):
    write_module(tmp_path, "fixture_app_mod", (
        "from fastapi import FastAPI\n"
        "app = FastAPI()\n"
        "@app.get('/x')\n"
        "def x():\n    return {}\n"
    ))
    found = messages(check_openapi.check(tmp_path, limits))
    assert any("GET /x: route has no summary" in m for m in found)


def test_openapi_check_tolerates_missing_app(tmp_path, limits):
    assert check_openapi.check(tmp_path, limits) == []


def test_openapi_check_reports_broken_app_import(tmp_path, limits):
    write_module(tmp_path, "fixture_app_mod", "raise RuntimeError('boom')\n")
    found = messages(check_openapi.check(tmp_path, limits))
    assert len(found) == 1 and "cannot import app" in found[0]


def test_empty_mcp_registry_passes():
    assert check_mcp_docs.inspect_tools({}) == []
    assert check_mcp_docs.inspect_tools([]) == []


def test_documented_mcp_tools_pass():
    tools = {"get_task": {"description": "Fetch a task", "input_schema": {"type": "object"}}}
    assert check_mcp_docs.inspect_tools(tools) == []


def test_mcp_tool_missing_description_and_schema_fails():
    tools = [{"name": "bad", "description": "  "}]
    problems = check_mcp_docs.inspect_tools(tools)
    assert problems == [("bad", "tool has no description"), ("bad", "tool has no JSON schema")]


def test_mcp_check_loads_registry_from_module(tmp_path, limits):
    write_module(tmp_path, "fixture_tools_mod", "TOOLS = {'t': {'description': 'd'}}\n")
    found = messages(check_mcp_docs.check(tmp_path, limits))
    assert found == ["t: tool has no JSON schema"]


def test_mcp_check_tolerates_missing_registry(tmp_path, limits):
    assert check_mcp_docs.check(tmp_path, limits) == []
