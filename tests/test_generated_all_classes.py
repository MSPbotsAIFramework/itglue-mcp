"""All four classes of generated tools are served: gating, descriptions, plain-text secrets only where meant, write outcomes."""

import json
from pathlib import Path

import httpx
import pytest
from mcp.server.fastmcp import FastMCP

from itglue_mcp.api import GeneratedOpsClient
from itglue_mcp.config import Settings
from itglue_mcp.credentials import Credentials
from itglue_mcp.tools import generated
from itglue_mcp.tools.generated_notes import SECRET_TOOLS
from itglue_mcp.tools.generated_ops import OPS

BY = {o["name"]: o for o in OPS}
CLASSES = ("read", "restricted_read", "write", "high_risk")
LEAD = "Returns a password / secret in plain text."
SPEC = Path("/work/in/allspecs/itglue.spec")


def make(handler):
    transport = httpx.MockTransport(handler)
    creds = Credentials("k", "https://api.example.test")
    mcp = FastMCP("t")
    generated.register(mcp, lambda: GeneratedOpsClient(creds, Settings(max_retries=0), transport), check_grant=lambda n: True)
    return mcp


async def run(mcp, name, args=None):
    out = await mcp.call_tool(name, args or {})
    return (out[0] if isinstance(out, tuple) else out)[0].text


def args_for(op, **more):
    value = {"integer": 7, "string": "7", "boolean": True, "number": 1}
    a = {p["py"]: (p["enum"][0] if p["enum"] else value[p["type"]]) for p in op["params"] if p["req"]}
    if op["body"] and op["body"]["req"]:
        a["body"] = {"data": {"type": "x", "attributes": {"id": 5, "name": "n"}}}
    return a | more


def first(cls, method=None):
    return next(o for o in OPS if o["cls"] == cls and (method is None or o["method"] == method))


def test_served_classes_and_counts():
    assert generated.SERVED == CLASSES
    assert generated.NEVER_SERVED == frozenset()
    assert len(OPS) == 212 and len(BY) == 212
    counts = {c: sum(o["cls"] == c for o in OPS) for c in CLASSES}
    assert all(counts.values()), counts


def test_every_operation_of_the_spec_has_a_tool():
    if not SPEC.exists():
        pytest.skip("spec not available")
    paths = json.loads(SPEC.read_text())["paths"]
    spec = {(m.upper(), p) for p, item in paths.items() for m in item if m in ("get", "post", "put", "patch", "delete")}
    assert spec == {(o["method"], o["path"]) for o in OPS}
    assert not any(o.get("deprecated") for item in paths.values() for o in item.values() if isinstance(o, dict))


def test_every_tool_is_registered_gated_without_confirm_and_marked_untested():
    mcp = make(lambda r: httpx.Response(200, json={}))
    tools = {t.name: t for t in mcp._tool_manager.list_tools()}
    assert set(tools) == set(BY)
    for name, t in tools.items():
        op = BY[name]
        assert t.meta["requiresExplicitGrant"] is True
        assert "confirm" not in t.parameters["properties"]
        assert "[not yet tested with a live account]" in t.description
        a = t.annotations
        if op["cls"] in ("read", "restricted_read"):
            assert a.readOnlyHint is True and a.destructiveHint is False
        else:
            assert a.readOnlyHint is False
            assert a.destructiveHint is (op["method"] in ("DELETE", "PATCH", "PUT") or op["cls"] == "high_risk")


def test_change_descriptions_say_what_changes_and_whether_a_delete_can_be_undone():
    mcp = make(lambda r: httpx.Response(200, json={}))
    for t in mcp._tool_manager.list_tools():
        op = BY[t.name]
        if op["cls"] not in ("write", "high_risk"):
            continue
        d = t.description
        if op["method"] == "DELETE":
            assert "cannot be undone" in d or "cannot be restored" in d, t.name
        elif op["method"] == "PATCH":
            assert "previous values are not kept" in d or "replaced" in d or "Changes" in d or "Updates" in d, t.name
        else:
            assert d.split(".")[0] and not d.startswith(("Create an", "Creates a new record")), t.name


def test_restricted_reads_say_what_sensitive_content_they_return():
    mcp = make(lambda r: httpx.Response(200, json={}))
    for t in mcp._tool_manager.list_tools():
        if BY[t.name]["cls"] == "restricted_read":
            assert "[secrets:" in t.description or "[sensitive:" in t.description, t.name


def test_secret_tools_are_restricted_reads_and_say_so_first():
    assert len(SECRET_TOOLS) == 8
    mcp = make(lambda r: httpx.Response(200, json={}))
    tools = {t.name: t for t in mcp._tool_manager.list_tools()}
    for name in SECRET_TOOLS:
        assert BY[name]["cls"] == "restricted_read"
        assert tools[name].description.startswith(LEAD)
    assert not any(t.description.startswith(LEAD) for n, t in tools.items() if n not in SECRET_TOOLS)


PASSWORD = {"data": [{"id": "9", "type": "passwords", "attributes": {
    "name": "Router admin", "username": "root", "password": "PLAINTEXT-" + "x" * 900, "otp-secret": "OTPSECRET", "notes": "n" * 700}}],
    "meta": {"total-count": 1}}


@pytest.mark.parametrize("name", [n for n in SECRET_TOOLS if "passwords" in n])
async def test_a_password_tool_returns_the_password_in_plain_text(name):
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json=PASSWORD)

    text = await run(make(handler), name, args_for(BY[name], show_password=True))
    assert "PLAINTEXT-" + "x" * 900 in text and "OTPSECRET" in text and "n" * 700 in text  # nothing cut
    assert seen[0].url.params["show_password"] == "true"


@pytest.mark.parametrize("name", [n for n in SECRET_TOOLS if "attachments" in n or "exports" in n])
async def test_file_and_export_tools_return_their_links(name):
    data = {"data": {"id": "3", "type": "attachments", "attributes": {"name": "keys.txt", "download-url": "https://files.example.test/a?token=SIGNED", "content": "Q" * 2000}}}
    text = await run(make(lambda r: httpx.Response(200, json=data)), name, args_for(BY[name]))
    assert "token=SIGNED" in text and "keys.txt" in text
    assert "Q" * 100 not in text and "file content" in text  # file bytes are never returned


async def test_secret_never_reaches_an_error_message_of_a_secret_tool():
    name = "itglue_get_passwords_by_id"
    for status in (404, 429, 500):
        text = await run(make(lambda r, s=status: httpx.Response(s, json={"errors": [{"detail": "boom"}]})), name, args_for(BY[name]))
        assert "PLAINTEXT" not in text and "error" in text


ORDINARY = [o for o in OPS if o["name"] not in SECRET_TOOLS and o["cls"] in ("read", "restricted_read")]


@pytest.mark.parametrize("name", [o["name"] for o in ORDINARY])
async def test_every_ordinary_read_still_strips_the_same_payload(name):
    answer = {"data": [{"id": "1", "type": "configurations", "attributes": {"name": "srv01", "password": "HELD", "otp-secret": "HELD"}}],
              "included": PASSWORD["data"] + [{"id": "8", "type": "attachments", "attributes": {"download-url": "HELD"}},
                                             {"id": "7", "type": "exports", "attributes": {"zip-password": "HELD"}}]}
    text = await run(make(lambda r: httpx.Response(200, json=answer)), name, args_for(BY[name]))
    assert "HELD" not in text and "PLAINTEXT" not in text and "OTPSECRET" not in text


@pytest.mark.parametrize("name", ["itglue_post_passwords", "itglue_patch_passwords_by_id", "itglue_post_organizations_by_organization_id_passwords"])
async def test_a_password_write_echoes_the_entry_without_the_secret(name):
    answer = {"data": {"id": "9", "type": "passwords", "attributes": {"name": "Router admin", "password": "HELD", "otp-secret": "HELD"}}}
    text = await run(make(lambda r: httpx.Response(201 if r.method == "POST" else 200, json=answer)), name, args_for(BY[name]))
    assert "HELD" not in text and '"id":"9"' in text and "Router admin" in text


async def test_an_attachment_upload_echo_keeps_the_id_but_not_the_link():
    name = "itglue_post_by_resource_type_by_resource_id_attachments"
    answer = {"data": {"id": "4", "type": "attachments", "attributes": {"attachment-file-name": "a.txt", "download-url": "https://x.example.test/?token=HELD"}}}
    text = await run(make(lambda r: httpx.Response(201, json=answer)), name, args_for(BY[name]))
    assert '"id":"4"' in text and "HELD" not in text


@pytest.mark.parametrize("sort_or_filter", [{"sort": "name"}, {"filter_name": "x"}])
async def test_a_filter_or_sort_on_an_ordinary_tool_cannot_bring_secrets_back(sort_or_filter):
    op = next(o for o in OPS if o["name"] == "itglue_get_configurations")
    names = {p["py"] for p in op["params"]}
    given = {k: v for k, v in sort_or_filter.items() if k in names}
    answer = {"data": [{"id": "1", "type": "configurations", "attributes": {"name": "srv", "password": "HELD"}}],
              "meta": {"total-count": 1}}
    text = await run(make(lambda r: httpx.Response(200, json=answer)), op["name"], args_for(op, **given))
    assert "HELD" not in text


def test_ordinary_tools_offer_no_parameter_that_selects_secrets():
    for o in ORDINARY:
        for p in o["params"]:
            if p["wire"] == "include":
                assert not {"passwords", "attachments"} & set(p["enum"] or ()), o["name"]
            if p["wire"].startswith(("filter[", "sort")) or p["wire"] == "sort":
                assert "password" not in (p["wire"].replace("password_category", "").replace("password_folder", "")), o["name"]


# ---- writes: sent once, outcome stated -------------------------------------------------------------------------------

WRITES = [first("write", "POST"), first("write", "PATCH"), first("high_risk", "DELETE")]


@pytest.mark.parametrize("op", WRITES, ids=lambda o: o["name"])
@pytest.mark.parametrize("status", [301, 307, 308, 500, 502, 503, 408])
async def test_unknown_outcome_says_check_first_and_is_not_retryable(op, status):
    calls = []

    def handler(r):
        calls.append(r)
        return httpx.Response(status, headers={"location": "https://elsewhere.example.test/"}, json={})

    err = json.loads(await run(make(handler), op["name"], args_for(op)))["error"]
    assert len(calls) == 1 and err["retryable"] is False
    assert "may already have been carried out" in err["message"] and "Check" in err["message"]


@pytest.mark.parametrize("op", WRITES, ids=lambda o: o["name"])
async def test_timeout_and_disconnect_are_unknown_too(op):
    for exc in (httpx.ReadTimeout("t"), httpx.RemoteProtocolError("p")):
        def handler(r, exc=exc):
            raise exc

        err = json.loads(await run(make(handler), op["name"], args_for(op)))["error"]
        assert err["retryable"] is False and "may already have been carried out" in err["message"]


@pytest.mark.parametrize("op", WRITES, ids=lambda o: o["name"])
async def test_429_is_not_executed_and_retryable(op):
    calls = []

    def handler(r):
        calls.append(r)
        return httpx.Response(429, headers={"retry-after": "0"})

    err = json.loads(await run(make(handler), op["name"], args_for(op)))["error"]
    assert len(calls) == 1 and err["retryable"] is True and err["code"] == "rate_limited"
    assert "Not carried out" in err["message"] and "Nothing was changed" in err["message"]


@pytest.mark.parametrize("op", WRITES, ids=lambda o: o["name"])
async def test_a_refusal_shows_the_vendors_reason(op):
    body = {"errors": [{"detail": "Name has already been taken"}]}
    err = json.loads(await run(make(lambda r: httpx.Response(422, json=body)), op["name"], args_for(op)))["error"]
    assert "Name has already been taken" in err["message"] and err["retryable"] is False and err["code"] == "invalid_argument"


@pytest.mark.parametrize("op", [first("write", "POST"), first("write", "PATCH")], ids=lambda o: o["name"])
async def test_an_empty_success_answer_is_unknown(op):
    answers = [httpx.Response(200, content=b""), httpx.Response(201, content=b"not json")]
    if op["method"] == "POST":
        answers.append(httpx.Response(200, json={}))  # a created record must come back
    for answer in answers:
        err = json.loads(await run(make(lambda r, a=answer: a), op["name"], args_for(op)))["error"]
        assert err["retryable"] is False and "may already have been carried out" in err["message"]


async def test_a_delete_answered_204_is_done():
    op = next(o for o in OPS if o["cls"] == "high_risk" and o["method"] == "DELETE" and not o["body"])
    assert json.loads(await run(make(lambda r: httpx.Response(204)), op["name"], args_for(op))) == {"ok": True}


async def test_a_write_does_not_follow_a_redirect():
    op = first("write", "PATCH")
    seen = []

    def handler(r):
        seen.append(str(r.url))
        return httpx.Response(302, headers={"location": "https://elsewhere.example.test/x"})

    await run(make(handler), op["name"], args_for(op))
    assert len(seen) == 1 and "elsewhere" not in seen[0]


async def test_a_read_is_retried_but_a_write_is_not():
    read = first("read")
    n = []

    def handler(r):
        n.append(1)
        return httpx.Response(200, json={"data": []}) if len(n) > 1 else httpx.Response(503)

    mcp = FastMCP("t")
    creds = Credentials("k", "https://api.example.test")
    settings = Settings(max_retries=2, call_budget_seconds=30)
    generated.register(mcp, lambda: GeneratedOpsClient(creds, settings, httpx.MockTransport(handler)), check_grant=lambda n: True)
    import asyncio

    real = asyncio.sleep

    async def fast(*a, **k):
        await real(0)

    asyncio.sleep = fast
    try:
        text = await run(mcp, read["name"], args_for(read))
    finally:
        asyncio.sleep = real
    assert len(n) == 2 and "error" not in text


# ---- paging ---------------------------------------------------------------------------------------------------------


async def test_a_cut_list_says_how_to_get_the_next_page():
    op = next(o for o in OPS if o["name"] == "itglue_get_contacts")
    rows = [{"id": str(i), "type": "contacts", "attributes": {"name": f"c{i}"}} for i in range(80)]
    text = await run(make(lambda r: httpx.Response(200, json={"data": rows})), op["name"], args_for(op))
    note = json.loads(text)["data"][-1]["_truncated"]
    assert "page_size" in note and "page_number" in note


async def test_a_secret_list_is_cut_with_the_same_hint():
    name = "itglue_get_passwords"
    rows = [{"id": str(i), "type": "passwords", "attributes": {"name": f"p{i}", "password": "pw"}} for i in range(80)]
    text = await run(make(lambda r: httpx.Response(200, json={"data": rows})), name, args_for(BY[name]))
    assert "page_number" in text and '"password":"pw"' in text


# ---- password folders and the user metrics tool -----------------------------------------------------------------------


async def test_the_password_folder_reads_return_folders_but_no_password_entries():
    name = "itglue_get_organizations_by_organization_id_password_fol_a8c759"
    answer = {"data": {"id": "2", "type": "password-folders", "attributes": {"name": "Network", "total-passwords-count": 3}},
              "included": [{"id": "9", "type": "passwords", "attributes": {"name": "HELD", "password": "HELD"}}]}
    text = await run(make(lambda r: httpx.Response(200, json=answer)), name, args_for(BY[name]))
    assert "Network" in text and "HELD" not in text


async def test_a_document_that_mentions_password_in_its_name_is_not_a_password_tool_leak():
    # a related item that points at a password folder is still held by an ordinary tool
    answer = {"included": [{"id": "5", "type": "related-items", "attributes": {"resource-type-name": "Password Folder", "resource-name": "HELD"}}]}
    name = "itglue_get_organizations_by_organization_id_contacts"
    text = await run(make(lambda r: httpx.Response(200, json=answer)), name, args_for(BY[name]))
    assert "HELD" not in text


async def test_the_user_metrics_operation_has_its_tool():
    op = BY["itglue_get_user_metrics"]
    seen = []

    def handler(r):
        seen.append(r)
        return httpx.Response(200, json={"data": [{"id": "1", "type": "user-metrics", "attributes": {"viewed": 2}}]})

    text = await run(make(handler), op["name"], args_for(op, filter_user_id=4))
    assert seen[0].url.path == "/user_metrics" and seen[0].url.params["filter[user_id]"] == "4" and '"viewed":2' in text
