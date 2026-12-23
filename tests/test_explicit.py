# Copyright 2026 MSPbots.ai
# SPDX-License-Identifier: Apache-2.0
"""Tools shipped switched off, over HTTP as a gateway or the Context Engine calls this server."""
import httpx
import pytest
from starlette.testclient import TestClient

from itglue_mcp.server import create_app
from itglue_mcp.tools import explicit
from itglue_mcp.tools.generated_ops import OPS

SECRET = "get_password"
OPEN = {explicit.HEADER: "1"}


@pytest.fixture
def rpc(monkeypatch, settings):
    sent = []

    async def send(client, request, **kw):
        sent.append(request)
        body = {"data": {"id": "5", "type": "passwords", "attributes": {"name": "n", "password": "s3cret"}}}
        return httpx.Response(200, json=body, request=request)

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    with TestClient(create_app(settings)) as client:

        def call(method, params=None, headers=None):
            r = client.post(
                "/mcp",
                json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
                headers={"Accept": "application/json, text/event-stream", "X-ITGlue-Api-Key": "k", **(headers or {})},
            )
            assert r.status_code == 200, r.text
            return r.json()["result"]

        call.sent = sent
        yield call


def tools(result):
    return {t["name"]: t for t in result["tools"]}


def test_listed_only_with_the_header(rpc):
    before = tools(rpc("tools/list"))
    after = tools(rpc("tools/list", headers=OPEN))
    new = set(after) - set(before)
    assert SECRET in new and new - {SECRET} == {op["name"] for op in OPS}  # all four classes, one gate
    assert all(after[n]["_meta"][explicit.MARK] is True for n in new)
    assert {n: after[n] for n in before} == before  # the tools in use are listed exactly as before
    assert set(tools(rpc("tools/list"))) == set(before)


def test_a_secret_is_read_only_with_the_header(rpc):
    call = {"name": SECRET, "arguments": {"id": "5"}}
    refused = rpc("tools/call", call)
    assert refused["isError"] and "Unknown tool" in refused["content"][0]["text"]
    assert not rpc.sent
    assert "s3cret" in rpc("tools/call", call, OPEN)["content"][0]["text"]
    assert len(rpc.sent) == 1


def test_a_generated_tool_is_refused_without_the_header(rpc):
    name = next(op["name"] for op in OPS if op["cls"] == "read")
    assert rpc("tools/call", {"name": name, "arguments": {}})["isError"]
    assert not rpc.sent


@pytest.mark.parametrize("cls", ["read", "write", "high_risk", "restricted_read"])
def test_no_class_runs_or_is_listed_without_the_header(rpc, cls):
    listed = tools(rpc("tools/list"))
    for name in [op["name"] for op in OPS if op["cls"] == cls]:
        assert name not in listed
        res = rpc("tools/call", {"name": name, "arguments": {}})
        assert res["isError"] and "Unknown tool" in res["content"][0]["text"]
    assert not rpc.sent
