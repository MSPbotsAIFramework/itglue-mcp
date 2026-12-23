# Copyright 2026 MSPbots.ai
# SPDX-License-Identifier: Apache-2.0
"""Tools that write twice keep the first result when the second write fails, and say how to finish."""

import httpx
import pytest
import respx

from conftest import BASE

pytestmark = pytest.mark.usefixtures("creds")

DOC = {"data": {"id": "9", "type": "documents", "attributes": {"name": "d"}}}
SECTION = {"data": {"id": "5", "type": "document-sections", "attributes": {}}}
PASSWORD = {"data": {"id": "7", "type": "passwords", "attributes": {"name": "p"}}}

OUTCOMES = {
    "429": (lambda: httpx.Response(429), True, "was not carried out"),
    "500": (lambda: httpx.Response(500), False, "may or may not have been carried out"),
    "timeout": (lambda: httpx.ReadTimeout("slow"), False, "may or may not have been carried out"),
}


def respond(kind):
    def side_effect(request):
        if kind == "timeout":
            raise httpx.ReadTimeout("slow", request=request)
        return httpx.Response(int(kind))

    return side_effect


@pytest.mark.parametrize("kind", OUTCOMES)
@respx.mock
async def test_create_document_keeps_the_document_when_the_section_fails(call, kind):
    respx.post(f"{BASE}/organizations/1/relationships/documents").mock(return_value=httpx.Response(201, json=DOC))
    section = respx.post(f"{BASE}/documents/9/relationships/sections").mock(side_effect=respond(kind))
    publish = respx.patch(f"{BASE}/documents/9/publish").mock(return_value=httpx.Response(200, json=DOC))
    out = await call("create_document", organization_id=1, name="d", content="<p>x</p>")
    assert section.call_count == 1 and publish.call_count == 0
    assert out["document"]["id"] == "9" and "section" not in out
    assert out["failed_step"] == "adding the content section"
    assert out["retryable"] is OUTCOMES[kind][1] and OUTCOMES[kind][2] in out["warning"]
    assert "create_document_section" in out["warning"] and "publish_document" in out["warning"]


@pytest.mark.parametrize("kind", OUTCOMES)
@respx.mock
async def test_create_document_keeps_the_section_when_publishing_fails(call, kind):
    respx.post(f"{BASE}/organizations/1/relationships/documents").mock(return_value=httpx.Response(201, json=DOC))
    respx.post(f"{BASE}/documents/9/relationships/sections").mock(return_value=httpx.Response(201, json=SECTION))
    publish = respx.patch(f"{BASE}/documents/9/publish").mock(side_effect=respond(kind))
    out = await call("create_document", organization_id=1, name="d", content="<p>x</p>")
    assert publish.call_count == 1
    assert out["document"]["id"] == "9" and out["section"]["id"] == "5" and "published" not in out
    assert out["failed_step"] == "publishing" and "publish_document" in out["warning"]
    assert out["retryable"] is OUTCOMES[kind][1] and OUTCOMES[kind][2] in out["warning"]


@pytest.mark.parametrize("kind", OUTCOMES)
@respx.mock
async def test_create_password_keeps_the_entry_when_the_move_fails(call, kind):
    respx.post(f"{BASE}/organizations/1/relationships/passwords").mock(return_value=httpx.Response(201, json=PASSWORD))
    move = respx.patch(f"{BASE}/passwords/7").mock(side_effect=respond(kind))
    out = await call("create_password", organization_id=1, name="p", password="s3cr3t-x", password_folder_id=4)
    assert move.call_count == 1
    assert out["id"] == "7" and out["failed_step"] == "moving the entry into the folder"
    assert out["retryable"] is OUTCOMES[kind][1] and OUTCOMES[kind][2] in out["warning"]
    assert "update_password" in out["warning"] and "s3cr3t-x" not in str(out)


@respx.mock
async def test_create_document_refused_second_step_reports_the_reason(call):
    respx.post(f"{BASE}/organizations/1/relationships/documents").mock(return_value=httpx.Response(201, json=DOC))
    respx.post(f"{BASE}/documents/9/relationships/sections").mock(
        return_value=httpx.Response(422, json={"errors": [{"detail": "content is too long"}]})
    )
    out = await call("create_document", organization_id=1, name="d", content="x")
    assert out["document"]["id"] == "9" and "content is too long" in out["warning"] and out["retryable"] is False


@pytest.mark.parametrize("method", ["POST", "PATCH", "DELETE"])
@pytest.mark.parametrize("kind", OUTCOMES)
@respx.mock
async def test_a_write_is_sent_once(call, method, kind):
    route = respx.route(method=method).mock(side_effect=respond(kind))
    if method == "POST":
        out = await call("create_document", organization_id=1, name="d")
    elif method == "PATCH":
        out = await call("publish_document", document_id=9)
    else:
        out = await call("delete_document_section", document_id=9, section_id=5)
    assert route.call_count == 1 and "error" in out
    assert out["error"]["retryable"] is OUTCOMES[kind][1]
    if kind != "429":
        assert "Check in IT Glue first" in out["error"]["message"]
    else:
        assert "Nothing was changed" in out["error"]["message"]


@respx.mock
async def test_reads_are_still_retried(call):
    route = respx.get(f"{BASE}/organizations/1/relationships/document_folders").mock(
        side_effect=[httpx.Response(429), httpx.Response(200, json={"data": [], "meta": {}})]
    )
    out = await call("list_document_folders", organization_id=1)
    assert route.call_count == 2 and "error" not in out


@pytest.mark.parametrize("empty", [httpx.Response(200), httpx.Response(204), httpx.Response(200, json={"data": {}})])
@respx.mock
async def test_empty_answer_to_creating_the_document_is_unknown(call, empty):
    respx.post(f"{BASE}/organizations/1/relationships/documents").mock(return_value=empty)
    section = respx.post(f"{BASE}/documents/9/relationships/sections")
    out = await call("create_document", organization_id=1, name="d", content="x")
    assert section.call_count == 0 and "document" not in out
    assert "Result unknown" in str(out) and "may already" in str(out)


@respx.mock
async def test_empty_answer_to_the_section_keeps_the_document(call):
    respx.post(f"{BASE}/organizations/1/relationships/documents").mock(return_value=httpx.Response(201, json=DOC))
    respx.post(f"{BASE}/documents/9/relationships/sections").mock(return_value=httpx.Response(200))
    publish = respx.patch(f"{BASE}/documents/9/publish")
    out = await call("create_document", organization_id=1, name="d", content="x")
    assert publish.call_count == 0 and out["document"]["id"] == "9"
    assert "section" not in out and "published" not in out
    assert out["failed_step"] == "adding the content section" and out["retryable"] is False
    assert "may or may not have been carried out" in out["warning"] and "publish_document" in out["warning"]


@respx.mock
async def test_empty_answer_to_a_standalone_section_is_unknown(call):
    respx.post(f"{BASE}/documents/9/relationships/sections").mock(return_value=httpx.Response(200))
    out = await call("create_document_section", document_id=9, section_type="text", content="x")
    assert "Result unknown" in str(out)


@respx.mock
async def test_empty_answer_to_creating_a_password_is_unknown(call):
    respx.post(f"{BASE}/organizations/1/relationships/passwords").mock(return_value=httpx.Response(200))
    move = respx.patch(f"{BASE}/passwords/7")
    out = await call("create_password", organization_id=1, name="p", password="s3cr3t-x", password_folder_id=4)
    assert move.call_count == 0 and "Result unknown" in str(out) and "refused" not in str(out)
    assert "s3cr3t-x" not in str(out)


HTML = httpx.Response(200, text="<html>oops</html>", headers={"content-type": "text/html"})


@respx.mock
async def test_non_json_answer_to_creating_the_document_is_unknown(call):
    respx.post(f"{BASE}/organizations/1/relationships/documents").mock(return_value=HTML)
    section = respx.post(f"{BASE}/documents/9/relationships/sections")
    out = await call("create_document", organization_id=1, name="d", content="x")
    assert section.call_count == 0 and "Result unknown" in str(out) and "may already" in str(out)
    assert out.get("retryable") is not True


@respx.mock
async def test_non_json_answer_to_the_section_keeps_the_document(call):
    respx.post(f"{BASE}/organizations/1/relationships/documents").mock(return_value=httpx.Response(201, json=DOC))
    respx.post(f"{BASE}/documents/9/relationships/sections").mock(return_value=HTML)
    publish = respx.patch(f"{BASE}/documents/9/publish")
    out = await call("create_document", organization_id=1, name="d", content="x")
    assert publish.call_count == 0 and out["document"]["id"] == "9"
    assert out["failed_step"] == "adding the content section" and out["retryable"] is False
    assert "may or may not have been carried out" in out["warning"]


@respx.mock
async def test_non_json_answer_to_publishing_keeps_document_and_section(call):
    respx.post(f"{BASE}/organizations/1/relationships/documents").mock(return_value=httpx.Response(201, json=DOC))
    respx.post(f"{BASE}/documents/9/relationships/sections").mock(return_value=httpx.Response(201, json=SECTION))
    respx.patch(f"{BASE}/documents/9/publish").mock(return_value=HTML)
    out = await call("create_document", organization_id=1, name="d", content="x")
    assert out["document"]["id"] == "9" and out["section"]["id"] == "5"
    assert out["failed_step"] == "publishing" and out["retryable"] is False
    assert "may or may not have been carried out" in out["warning"]


@respx.mock
async def test_non_json_answer_to_a_standalone_section_is_unknown(call):
    section = respx.post(f"{BASE}/documents/9/relationships/sections").mock(return_value=HTML)
    out = await call("create_document_section", document_id=9, section_type="text", content="x")
    assert section.call_count == 1 and "Result unknown" in str(out) and "may already" in str(out)


@respx.mock
async def test_non_json_answer_to_creating_a_password_is_unknown(call):
    respx.post(f"{BASE}/organizations/1/relationships/passwords").mock(return_value=HTML)
    move = respx.patch(f"{BASE}/passwords/7")
    out = await call("create_password", organization_id=1, name="p", password="s3cr3t-x", password_folder_id=4)
    assert move.call_count == 0 and "Result unknown" in str(out) and "s3cr3t-x" not in str(out)


@respx.mock
async def test_non_json_answer_to_the_password_move_keeps_the_entry(call):
    respx.post(f"{BASE}/organizations/1/relationships/passwords").mock(return_value=httpx.Response(201, json=PASSWORD))
    respx.patch(f"{BASE}/passwords/7").mock(return_value=HTML)
    out = await call("create_password", organization_id=1, name="p", password="s3cr3t-x", password_folder_id=4)
    assert out["id"] == "7" and out["failed_step"] == "moving the entry into the folder"
    assert out["retryable"] is False and "may or may not have been carried out" in out["warning"]
    assert "s3cr3t-x" not in str(out)


@respx.mock
async def test_non_json_answer_to_a_read_is_still_retryable(call):
    respx.get(f"{BASE}/organizations/1").mock(return_value=HTML)
    out = await call("get_organization", id="1")
    assert "not JSON" in str(out)


@pytest.mark.parametrize("resp", [
    lambda: httpx.Response(200),
    lambda: httpx.Response(204),
    lambda: httpx.Response(200, json=[1]),
    lambda: httpx.Response(200, json={"data": "x"}),
    lambda: httpx.Response(408),
])
@respx.mock
async def test_handwritten_write_with_unreadable_answer_is_result_unknown(call, resp):
    respx.post(f"{BASE}/organizations/1/relationships/locations").mock(side_effect=lambda r: resp())
    out = await call("create_location", organization_id=1, name="x")
    text = str(out)
    assert "may already have been carried out" in text and "false" in text.lower()


def test_body_secrets_picks_secret_named_values():
    from itglue_mcp.api import _body_secrets

    body = {"data": {"attributes": {"name": "n", "password": "SECRETPW1", "otp-secret": "ABCDEFG", "notes": "keep"}}}
    assert sorted(_body_secrets(body)) == ["ABCDEFG", "SECRETPW1"]


@pytest.mark.parametrize("payload", [{}, {"data": []}, {"foo": 1}])
@respx.mock
async def test_handwritten_write_answer_without_record_is_result_unknown(call, payload):
    respx.post(f"{BASE}/organizations/1/relationships/locations").mock(return_value=httpx.Response(200, json=payload))
    out = str(await call("create_location", organization_id=1, name="x"))
    assert "may already have been carried out" in out
